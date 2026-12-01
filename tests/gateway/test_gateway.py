"""No live credentials, database or provider calls. Real relay and handler paths."""
from io import BytesIO
import hashlib
import hmac
import json
import threading
import time
from urllib.parse import urlencode

import httpx
import pytest

from api import rb2b_webhook, slack_enrich, slack_reply_drafts
from outreach_gateway import relay
from outreach_gateway.app import App, Capture, Config
from outreach_gateway.runtime import BackgroundBusy, BackgroundPool, Batch, defer, defer_async


KEYS = {name: name + "_" + "x" * 40 for name in relay.ROUTES}
SLACK_SECRET = "test-only-slack-signing-secret"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("OUTREACH_GATEWAY_MODE", "relay")
    monkeypatch.setenv("OUTREACH_GATEWAY_URL", "https://gateway.example.test")
    monkeypatch.setenv("SLACK_SIGNING_SECRET", SLACK_SECRET)
    monkeypatch.setattr(slack_enrich, "SLACK_SIGNING_SECRET", SLACK_SECRET)
    for kind, variable in relay.KEYS.items():
        monkeypatch.setenv(variable, KEYS[kind])
    monkeypatch.setattr(slack_enrich.psycopg, "connect", lambda *a, **kw: pytest.fail("Unexpected database I/O"))
    monkeypatch.setattr(slack_enrich, "_slack_api", lambda *a, **kw: pytest.fail("Unexpected Slack I/O"))


def invoke(app, path, *, key="", body=b"", method="POST", headers=None, query=""):
    env = {"PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": method,
           "HTTP_AUTHORIZATION": "Bearer " + key, "CONTENT_LENGTH": str(len(body)),
           "CONTENT_TYPE": "application/json", "wsgi.input": BytesIO(body), **(headers or {})}
    response = {}
    def start(status, headers):
        response.update(status=int(status.split()[0]), headers=dict(headers))
    iterable = app(env, start)
    response["body"] = b"".join(iterable)
    iterable.close()
    return response


@pytest.fixture
def app():
    instance = App(Config(KEYS, {name: "fake-" + name for name in ("slack", "social", "status")}, "test-release"),
                   probe=lambda *_: None)
    yield instance
    instance.close()


@pytest.mark.parametrize("kind", relay.ROUTES)
def test_anonymous_and_wrong_scope_rejected(app, kind):
    method = "GET" if kind in {"health", "status"} else "POST"
    for key in ("", "bad", KEYS["health" if kind != "health" else "slack"]):
        assert invoke(app, relay.ROUTES[kind], key=key, method=method)["status"] == 401


@pytest.mark.parametrize("path", ["/", "/sql", "/admin", "/v1/campaigns", "/v1/slack/interactions/", "/v1/health/extra"])
def test_no_generic_database_or_campaign_endpoint(app, path):
    assert invoke(app, path, key=KEYS["slack"], body=b"SELECT 1")["status"] == 404


def test_health_is_authenticated_read_only_and_not_a_write_capability(app):
    response = invoke(app, relay.ROUTES["health"], key=KEYS["health"], method="GET")
    assert response["status"] == 200
    assert json.loads(response["body"])["database_roles_restricted"] is True
    assert json.loads(response["body"])["checked"] == ["slack", "social", "status"]
    assert response["headers"]["Cache-Control"] == "no-store"
    assert invoke(app, relay.ROUTES["health"], key=KEYS["health"])["status"] == 405
    assert invoke(app, relay.ROUTES["health"], key=KEYS["health"], method="GET", query="sql=SELECT+1")["status"] == 404


def test_health_failure_redacts_connection_error(app):
    def fail(*_):
        raise RuntimeError("postgresql://admin:private-password@localhost/db")
    app.probe = fail
    response = invoke(app, relay.ROUTES["health"], key=KEYS["health"], method="GET")
    assert response["status"] == 503
    assert response["body"] == b'{"ok":false}'


def signed(body, timestamp=None):
    timestamp = timestamp or str(int(time.time()))
    signature = "v0=" + hmac.new(SLACK_SECRET.encode(), b"v0:" + timestamp.encode() + b":" + body, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": timestamp, "X-Slack-Signature": signature}


def test_origin_requires_slack_signature_even_with_gateway_key(app):
    body = urlencode({"payload": json.dumps({"type": "block_actions"})}).encode()
    assert invoke(app, relay.ROUTES["slack"], key=KEYS["slack"], body=body)["status"] == 401
    headers = signed(body, str(int(time.time()) - 1000))
    mapped = {"HTTP_" + k.upper().replace("-", "_"): v for k, v in headers.items()}
    assert invoke(app, relay.ROUTES["slack"], key=KEYS["slack"], body=body, headers=mapped)["status"] == 401


def test_retired_rb2b_route_absent_even_with_old_credentials(app, monkeypatch):
    old_key = "old-rb2b-key-" + "x" * 40
    monkeypatch.setenv("OUTREACH_GATEWAY_RB2B_KEY", old_key)
    monkeypatch.setenv("RB2B_DATABASE_URL", "fake-configured-database")
    for key in ("", old_key, *KEYS.values()):
        response = invoke(app, "/v1/rb2b/intake", key=key, body=b"{}")
        assert response["status"] == 404


def install_transport(app, monkeypatch):
    client_class = httpx.Client
    requests = []
    def dispatch(request):
        requests.append(request)
        header_map = {"HTTP_" + k.upper().replace("-", "_"): v for k, v in request.headers.items()
                      if k not in {"content-type", "content-length", "authorization"}}
        header_map["CONTENT_TYPE"] = request.headers.get("content-type", "")
        response = invoke(app, request.url.path, key=request.headers["authorization"][7:],
                          method=request.method, body=request.read(), headers=header_map)
        return httpx.Response(response["status"], headers=response["headers"], content=response["body"])
    def client(**kwargs):
        assert kwargs["follow_redirects"] is False
        assert kwargs["trust_env"] is False
        return client_class(transport=httpx.MockTransport(dispatch), **kwargs)
    monkeypatch.setattr(relay.httpx, "Client", client)
    return requests


def test_signed_slack_goes_through_relay_and_real_origin_dispatch(app, monkeypatch):
    requests = install_transport(app, monkeypatch)
    handled = []
    body = urlencode({"payload": json.dumps({"type": "synthetic-test"})}).encode()
    monkeypatch.setattr(slack_enrich, "interaction_intent", lambda payload: "test")
    monkeypatch.setitem(slack_enrich._HANDLER_BY_INTENT, "test", "test_action")
    def action(self, body):
        handled.append(body)
        self._respond_json({"ok": True})
    monkeypatch.setattr(slack_enrich.handler, "test_action", action, raising=False)
    outer = Capture(body, signed(body), "/api/slack_enrich")
    outer._gateway_origin = False
    assert relay.maybe_relay(outer, "slack")
    assert outer.status == 200 and json.loads(outer.wfile.getvalue()) == {"ok": True}
    assert handled == [body.decode()]
    assert len(requests) == 1
    assert requests[0].read() == body


@pytest.mark.parametrize("mode", ["", "legacy", "relay", "origin"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_retired_webhook_never_reads_or_dispatches(monkeypatch, mode, method):
    from unittest.mock import Mock
    monkeypatch.setenv("OUTREACH_GATEWAY_MODE", mode)
    monkeypatch.setenv("RB2B_DATABASE_URL", "fake-configured")
    monkeypatch.setenv("RB2B_WEBHOOK_TOKEN", "old-token-" + "x" * 40)
    monkeypatch.setattr(relay, "forward", lambda *a: pytest.fail("Retired webhook forwarded"))
    monkeypatch.setattr(rb2b_webhook, "notify_intake_failure", lambda *a: pytest.fail("Retired webhook alerted"))
    captured = type("RetiredHandler", (Capture, rb2b_webhook.handler), {})
    handler = captured(b'{"valid":"or invalid makes no difference"}', {}, "/api/rb2b_webhook?token=" + "old-token-" + "x" * 40)
    handler.rfile = Mock(read=Mock(side_effect=AssertionError("Must not read retired intake")))
    getattr(handler, "do_" + method)()
    assert handler.status == 410
    assert json.loads(handler.wfile.getvalue()) == {"error": "rb2b_discontinued"}


def test_retired_kind_cannot_relay_even_in_legacy_mode(monkeypatch):
    monkeypatch.setenv("OUTREACH_GATEWAY_MODE", "legacy")
    monkeypatch.setattr(relay, "forward", lambda *a: pytest.fail("Retired kind forwarded"))
    handler = Capture(b"{}", {}, "/api/rb2b_webhook")
    assert relay.maybe_relay(handler, "rb2b")
    assert handler.status == 404


def test_unsigned_slack_never_reaches_backend(monkeypatch):
    monkeypatch.setattr(relay, "forward", lambda *a: pytest.fail("Forwarded unauthenticated Slack"))
    outer = Capture(b"payload=%7B%7D", {}, "/api/slack_enrich")
    outer._gateway_origin = False
    assert relay.maybe_relay(outer, "slack") and outer.status == 401


@pytest.mark.parametrize("origin", ["http://localhost:8788", "https://user:pass@example.test", "https://x.test/path", "https://x.test?token=a", "https://x.test/#a", "https://x.test:5432"])
def test_invalid_origin_fails_closed(monkeypatch, origin):
    monkeypatch.setenv("OUTREACH_GATEWAY_URL", origin)
    outer = Capture(b"", {}, "/api/gateway_health")
    relay.forward(outer, "health", b"")
    assert outer.status == 503


def test_relay_failure_has_no_db_fallback_or_post_retry(monkeypatch):
    attempts = []
    client_class = httpx.Client
    def fail(request):
        attempts.append(request)
        raise httpx.ReadTimeout("secret upstream details", request=request)
    monkeypatch.setattr(relay.httpx, "Client", lambda **kw: client_class(transport=httpx.MockTransport(fail), **kw))
    outer = Capture(b"", {}, "/api/gateway_health")
    relay.forward(outer, "health", b"")
    assert outer.status == 502 and len(attempts) == 1
    assert b"secret upstream details" not in outer.wfile.getvalue()


def test_background_jobs_start_after_ack_and_keep_work_on_disconnect(app, monkeypatch):
    started = threading.Event()
    body = urlencode({"payload": json.dumps({"type": "synthetic-test"})}).encode()
    monkeypatch.setattr(slack_enrich, "interaction_intent", lambda _: "test")
    monkeypatch.setitem(slack_enrich._HANDLER_BY_INTENT, "test", "test_action")
    def action(self, body):
        assert slack_enrich._after_ack(started.set)
        assert not started.is_set()
        self._respond_text(200, "")
    monkeypatch.setattr(slack_enrich.handler, "test_action", action, raising=False)
    headers = {"HTTP_" + k.upper().replace("-", "_"): v for k, v in signed(body).items()}
    result = []
    response = app({"PATH_INFO": relay.ROUTES["slack"], "REQUEST_METHOD": "POST",
                    "HTTP_AUTHORIZATION": "Bearer " + KEYS["slack"], "CONTENT_LENGTH": str(len(body)),
                    "wsgi.input": BytesIO(body), **headers}, lambda status, _: result.append(status))
    assert result == ["200 OK"] and not started.is_set()
    response.close()
    assert started.wait(2)
    response.close()  # No duplicate dispatch.


def test_drafts_use_persistent_host_runtime_without_vercel_ipc(monkeypatch):
    finished = threading.Event()
    async def work(data, api):
        finished.set()
    monkeypatch.setattr(slack_reply_drafts, "run", work)
    pool = BackgroundPool(1)
    try:
        with Batch(pool) as batch:
            slack_reply_drafts.schedule({}, slack_enrich)
            assert not finished.is_set()
        batch.start()
        assert finished.wait(2)
    finally:
        pool.close()


def test_background_saturation_rejects_before_ack_and_releases_reservation():
    pool = BackgroundPool(1)
    try:
        with pytest.raises(BackgroundBusy):
            with Batch(pool):
                assert defer(lambda: None)
                defer(lambda: None)
        with Batch(pool) as batch:
            assert defer_async(lambda: None)
        batch.cancel()
        assert not defer(lambda: None)
    finally:
        pool.close()


def test_source_provider_token_never_accepted_as_gateway_key(app):
    assert invoke(app, relay.ROUTES["slack"], key=SLACK_SECRET, body=b"{}")["status"] == 401


@pytest.mark.parametrize("mode", ["", "origin", "invalid"])
def test_partial_or_wrong_relay_configuration_cannot_fall_back(monkeypatch, mode):
    monkeypatch.setenv("OUTREACH_GATEWAY_MODE", mode)
    outer = Capture(b"payload=%7B%7D", {}, "/api/slack_enrich")
    outer._gateway_origin = False
    assert relay.maybe_relay(outer, "slack")
    assert outer.status == 503


def test_waitress_over_real_loopback_http(app):
    from waitress import create_server
    server = create_server(app, host="127.0.0.1", port=0, threads=2,
                           asyncore_loop_timeout=0.1, max_request_body_size=512 * 1024)
    closing = threading.Event()
    def run_server():
        try:
            server.run()
        except OSError as exc:
            if not (closing.is_set() and getattr(exc, "winerror", None) == 10038):
                raise
    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.effective_port}"
        with httpx.Client(timeout=3, trust_env=False) as client:
            assert client.get(base + "/v1/health").status_code == 401
            response = client.get(base + "/v1/health", headers={"Authorization": "Bearer " + KEYS["health"]})
            assert response.status_code == 200 and response.json()["release"] == "test-release"
            assert client.post(base + "/v1/slack/interactions", content=b"{}",
                               headers={"Authorization": "Bearer " + KEYS["health"]}).status_code == 401
            assert client.post(base + "/v1/rb2b/intake", content=b"{}",
                               headers={"Authorization": "Bearer " + KEYS["slack"]}).status_code == 404
        # Check rejection at the headers, before uploading an oversized body.
        # Sending the entire body races the server's early close on Windows.
        from http.client import HTTPConnection
        oversized = HTTPConnection("127.0.0.1", int(server.effective_port), timeout=3)
        try:
            oversized.request("POST", "/v1/slack/interactions", headers={"Content-Length": str(512 * 1024 + 1)})
            assert oversized.getresponse().status == 413
        finally:
            oversized.close()
    finally:
        closing.set()
        server.close()
        thread.join(timeout=2)


def test_host_config_requires_local_database_role():
    from outreach_gateway.permissions import require_local_database
    for url in ("postgresql://user:password@public.example.test/db", "postgresql://user:password@100.122.253.85/db", "dbname=db user=test"):
        with pytest.raises(ValueError):
            require_local_database(url)
    assert require_local_database("postgresql://gateway:password@127.0.0.1/db")["user"] == "gateway"
    with pytest.raises(ValueError):
        require_local_database("host=127.0.0.1 hostaddr=203.0.113.4 user=gateway dbname=db")


def test_host_preparation_no_longer_requires_rb2b(tmp_path, monkeypatch, capsys):
    from outreach_gateway import prepare
    env = {"OUTREACH_GATEWAY_MODE": "origin", "DATABASE_URL": "postgresql://gateway:password@127.0.0.1/db",
           **{relay.KEYS[kind]: KEYS[kind] for kind in ("slack", "health")},
           **{key: "synthetic-value" for key in prepare.PROVIDER_KEYS}}
    config = Config.from_env(env)
    assert config.databases == {"slack": env["DATABASE_URL"]}
    assert set(config.keys) == {"slack", "health"}
    duplicate = {**env, "OUTREACH_GATEWAY_HEALTH_KEY": KEYS["slack"]}
    with pytest.raises(ValueError, match="distinct"):
        Config.from_env(duplicate)
    monkeypatch.setattr("sys.argv", ["prepare", "--admin-env-file", str(tmp_path / "absent.env"),
                                   "--output", str(tmp_path / "gateway.env")])
    prepare.main()
    plan = json.loads(capsys.readouterr().out)
    assert plan["new_roles"] == {"slack": "openoutreach_gateway_slack"}
    assert set(plan["grants"]) == {"slack"}
    assert not any("rb2b" in table for table in plan["grants"]["slack"][0])
    assert not (tmp_path / "gateway.env").exists()


@pytest.mark.parametrize("privileged", [(True, False, False, False, False), (False, False, True, False, False), (False, False, False, False, True)])
def test_current_superuser_style_database_role_is_rejected(monkeypatch, privileged):
    from unittest.mock import MagicMock
    from outreach_gateway import permissions
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.execute.return_value.fetchone.return_value = privileged
    monkeypatch.setattr(permissions.psycopg, "connect", lambda *a, **kw: conn)
    with pytest.raises(ValueError, match="privileged"):
        permissions.check_database("postgresql://gateway:password@127.0.0.1/db", "slack")
