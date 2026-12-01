import json
from unittest.mock import Mock

import pytest

from outreach_gateway import social, status
from outreach_gateway.app import App, Config
from outreach_gateway.permissions import DATABASE_VARS
from outreach_gateway.relay import KEYS, ROUTES
from test_gateway import invoke

TOKENS = {name: name + "-" + "x" * 40 for name in KEYS}


def task(kind="repost", **changes):
    data = {"kind": kind, "operation": "put", "externalRef": "synthetic-ref", "operator": "Arian",
            "commentary": "Approved copy\n\nUnicode: café 🦉", "scheduledFor": "2027-01-03T12:00:00Z"}
    if kind == "repost":
        data["postUrl"] = "https://www.linkedin.com/feed/update/urn:li:activity:7000000000000000001/"
    return {**data, **changes}


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(social.psycopg, "connect", Mock(side_effect=AssertionError("No live DB")))
    instance = App(Config(TOKENS, {name: "fake-" + name for name in DATABASE_VARS}), probe=lambda *_: None)
    yield instance
    instance.close()


@pytest.mark.parametrize("scope", KEYS)
def test_keys_only_authorize_their_scope(app, monkeypatch, scope):
    calls = []
    monkeypatch.setattr(social, "handle", lambda *args: calls.append(args) or {"status": "queued"})
    for other, token in TOKENS.items():
        if other == scope:
            continue
        response = invoke(app, ROUTES[scope], key=token, body=json.dumps(task()).encode(),
                          method="GET" if scope in {"health", "status"} else "POST")
        assert response["status"] == 401
    assert calls == []


@pytest.mark.parametrize("bad", [[], None, {"kind": []}, task(kind="crm"), task(operation="delete"),
    task(sql="SELECT 1"), task(operator="someone-else"), task(operator=[]), task(scheduledFor="2027-01-01T12:00:00"),
    task(postUrl="https://evil.test/post"), task(commentary="x" * 3001), task(status="sent"),
    task("post", commentary=""), task("post", mediaKind=[]), task("post", mediaKind="image", mediaUrl="http://localhost/file"),
    {"kind": "post", "operation": "status", "externalRefs": ["x"] * 501}])
def test_invalid_social_requests_never_connect(app, bad):
    response = invoke(app, ROUTES["social"], key=TOKENS["social"], body=json.dumps(bad).encode())
    assert response["status"] == 400
    social.psycopg.connect.assert_not_called()


def test_social_exact_payload_and_error_redaction(app, monkeypatch):
    calls = []
    monkeypatch.setattr(social, "handle", lambda *args: calls.append(args) or {"status": "queued"})
    payload = task()
    response = invoke(app, ROUTES["social"], key=TOKENS["social"], body=json.dumps(payload).encode())
    assert response["status"] == 200 and calls == [("fake-social", payload)]
    for error, expected in [(social.PayloadConflict("private"), 409), (RuntimeError("password=private"), 503)]:
        monkeypatch.setattr(social, "handle", Mock(side_effect=error))
        response = invoke(app, ROUTES["social"], key=TOKENS["social"], body=json.dumps(payload).encode())
        assert response["status"] == expected and b"private" not in response["body"]


def test_status_has_no_write_method_and_preserves_stopped_heartbeat(app, monkeypatch):
    read = Mock(return_value={"heartbeats": [{"sender": "Arian", "lastAlive": None, "runtimeMode": "email_only"}]})
    monkeypatch.setattr(status, "handle", read)
    assert invoke(app, ROUTES["status"], key=TOKENS["status"], body=b"{}")["status"] == 405
    read.assert_not_called()
    response = invoke(app, ROUTES["status"], key=TOKENS["status"], method="GET")
    assert response["status"] == 200 and json.loads(response["body"])["heartbeats"][0]["lastAlive"] is None
    read.assert_called_once_with("fake-status")


def test_slack_only_installation_can_start_before_optional_scopes():
    env = {"OUTREACH_GATEWAY_MODE": "origin", "DATABASE_URL": "postgresql://slack:fake@127.0.0.1/db",
           "SLACK_SIGNING_SECRET": "synthetic", "SLACK_BOT_TOKEN": "synthetic", "LLM_API_KEY": "synthetic", "AI_MODEL": "synthetic",
           KEYS["slack"]: TOKENS["slack"], KEYS["health"]: TOKENS["health"]}
    config = Config.from_env(env)
    app = App(config, probe=lambda *_: None)
    try:
        assert invoke(app, ROUTES["social"], key=TOKENS["social"], body=b"{}")["status"] == 404
    finally:
        app.close()
    with pytest.raises(ValueError):
        Config.from_env({**env, KEYS["status"]: TOKENS["status"]})
    with pytest.raises(ValueError):
        Config.from_env({**env, DATABASE_VARS["status"]: env["DATABASE_URL"]})
    with pytest.raises(ValueError, match="separate"):
        Config.from_env({**env, KEYS["status"]: TOKENS["status"], DATABASE_VARS["status"]: env["DATABASE_URL"]})


def test_supported_media_keeps_exact_fingerprint():
    payload = task("post", mediaKind="document", mediaUrl="https://cdn.sanity.io/files/9z0vtvpx/production/" + "a" * 40 + ".pdf",
                   mediaSha256="b" * 64, mediaBytes=1234, mediaName="approved.pdf", documentTitle="Approved title")
    _, _, values = social.validate(payload)
    assert values["media_sha256"] == payload["mediaSha256"] and values["commentary"] == payload["commentary"]
    with pytest.raises(social.InvalidRequest):
        social.validate({**payload, "mediaUrl": payload["mediaUrl"].replace("9z0vtvpx", "0va4l2uz")})
