import json
import os
from datetime import datetime, timezone

import pytest

from campaign_dashboard import auth, config, http, local, metrics, page, store

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
DB_URL = "postgresql://dashuser:dbpass@db.example.com:5432/oo"
CLIENT_ID = "fake-client-id.apps.example.com"
CLIENT_SECRET = "fake-client-secret-value"
ARIAN_TOKEN = "fake-refresh-token-arian"
EDDY_TOKEN = "fake-refresh-token-eddy"
ARIAN_ENV = config.MAILBOXES["arian_boundera"].token_env
EDDY_ENV = config.MAILBOXES["eddy_boundera"].token_env


def write_env(tmp_path, text=f"DATABASE_URL={DB_URL}\nSLACK_BOT_TOKEN=x\n"):
    # not named ".env": the isolated QA harness refuses to open any such file
    path = tmp_path / "dashboard.env"
    path.write_text(text)
    return path


def write_token(gmail_dir, key, refresh_token, client_id=CLIENT_ID, drop=()):
    gmail_dir.mkdir(exist_ok=True)
    data = {
        "token": "fake-access-token",
        "client_id": client_id,
        "client_secret": CLIENT_SECRET,
        "refresh_token": refresh_token,
        "scopes": ["https://www.googleapis.com/auth/gmail.readonly"],
    }
    for name in drop:
        data.pop(name)
    path = gmail_dir / f"{key}-token.json"
    path.write_text(json.dumps(data))
    return path


@pytest.fixture
def gmail_dir(tmp_path):
    return tmp_path / "gmail"


def test_database_url_comes_from_the_env_file(tmp_path, gmail_dir):
    env = local.build_env(write_env(tmp_path), gmail_dir, {})
    assert env["DATABASE_URL"] == DB_URL


def test_the_process_environment_wins_over_the_env_file(tmp_path, gmail_dir):
    env = local.build_env(write_env(tmp_path), gmail_dir, {"DATABASE_URL": "postgresql://other/db"})
    assert env["DATABASE_URL"] == "postgresql://other/db"


@pytest.mark.parametrize("text", [None, "SLACK_BOT_TOKEN=x\n"])
def test_a_missing_database_url_stops_with_the_file_path(tmp_path, gmail_dir, text):
    env_file = write_env(tmp_path, text) if text is not None else tmp_path / "missing.env"
    with pytest.raises(SystemExit) as exc:
        local.build_env(env_file, gmail_dir, {})
    assert str(env_file) in str(exc.value.code)
    assert "SLACK_BOT_TOKEN" not in str(exc.value.code)


def test_other_env_file_values_are_not_copied(tmp_path, gmail_dir, monkeypatch):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    env = local.build_env(write_env(tmp_path), gmail_dir, {})
    assert "SLACK_BOT_TOKEN" not in env
    assert "SLACK_BOT_TOKEN" not in os.environ


def test_both_token_files_fill_the_gmail_variables(tmp_path, gmail_dir):
    write_token(gmail_dir, "arian_boundera", ARIAN_TOKEN)
    write_token(gmail_dir, "eddy_boundera", EDDY_TOKEN)
    env = local.build_env(write_env(tmp_path), gmail_dir, {})
    assert env["GMAIL_READONLY_CLIENT_ID"] == CLIENT_ID
    assert env["GMAIL_READONLY_CLIENT_SECRET"] == CLIENT_SECRET
    assert env[ARIAN_ENV] == ARIAN_TOKEN
    assert env[EDDY_ENV] == EDDY_TOKEN


def test_only_arians_token_file_leaves_eddy_out(tmp_path, gmail_dir):
    write_token(gmail_dir, "arian_boundera", ARIAN_TOKEN)
    env = local.build_env(write_env(tmp_path), gmail_dir, {})
    assert env[ARIAN_ENV] == ARIAN_TOKEN
    assert EDDY_ENV not in env


def test_a_token_file_without_a_refresh_token_counts_as_absent(tmp_path, gmail_dir):
    write_token(gmail_dir, "arian_boundera", ARIAN_TOKEN, drop=("refresh_token",))
    env = local.build_env(write_env(tmp_path), gmail_dir, {})
    assert ARIAN_ENV not in env
    assert "GMAIL_READONLY_CLIENT_ID" not in env


def test_no_gmail_directory_means_no_gmail_variables(tmp_path, gmail_dir):
    env = local.build_env(write_env(tmp_path), gmail_dir, {})
    assert not [name for name in env if name.startswith("GMAIL_")]


def test_different_oauth_clients_stop_without_printing_values(tmp_path, gmail_dir):
    write_token(gmail_dir, "arian_boundera", ARIAN_TOKEN)
    write_token(gmail_dir, "eddy_boundera", EDDY_TOKEN, client_id="another-client.apps.example.com")
    with pytest.raises(SystemExit) as exc:
        local.build_env(write_env(tmp_path), gmail_dir, {})
    message = str(exc.value.code)
    assert "different OAuth clients" in message
    for value in (CLIENT_ID, "another-client.apps.example.com", CLIENT_SECRET, ARIAN_TOKEN, EDDY_TOKEN):
        assert value not in message


def test_token_files_are_left_untouched(tmp_path, gmail_dir):
    paths = [
        write_token(gmail_dir, "arian_boundera", ARIAN_TOKEN),
        write_token(gmail_dir, "eddy_boundera", EDDY_TOKEN),
    ]
    before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths]
    local.build_env(write_env(tmp_path), gmail_dir, {})
    assert [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths] == before


def test_each_process_gets_fresh_dashboard_secrets(tmp_path, gmail_dir):
    first = local.build_env(write_env(tmp_path), gmail_dir, {})
    second = local.build_env(write_env(tmp_path), gmail_dir, {})
    for name, minimum in (
        ("DASHBOARD_PASSWORD", auth.MIN_PASSWORD_LENGTH),
        ("DASHBOARD_COOKIE_SECRET", auth.MIN_COOKIE_SECRET_LENGTH),
    ):
        assert len(first[name]) >= minimum
        assert first[name] != second[name]


class FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def make_app(tmp_path, gmail_dir, port=8787):
    env = local.build_env(write_env(tmp_path), gmail_dir, {})
    return local.LocalApp(env, FakeConn, port, clock=lambda: NOW)


def test_the_page_opens_signed_in_without_a_cookie(tmp_path, gmail_dir):
    response = make_app(tmp_path, gmail_dir).handle("GET", "/dashboard", {"host": "localhost:8787"}, b"")
    assert response.status == 200
    assert response.body == page.APP_HTML.encode()
    assert b"Refresh" in response.body


def test_the_data_view_answers_json(tmp_path, gmail_dir, monkeypatch):
    monkeypatch.setattr(store, "tables_ready", lambda conn: True)
    monkeypatch.setattr(store, "last_scans", lambda conn: {})
    monkeypatch.setattr(metrics, "list_campaigns", lambda conn, **kw: [{"id": 1}])
    response = make_app(tmp_path, gmail_dir).handle("GET", "/dashboard?view=data", {"host": "127.0.0.1:8787"}, b"")
    assert response.status == 200
    body = json.loads(response.body)
    assert body["campaigns"] == [{"id": 1}]
    assert body["schedule"] == page.SCHEDULE_LABEL


def test_a_garbage_cookie_from_the_caller_is_replaced(tmp_path, gmail_dir):
    headers = {"host": "localhost:8787", "cookie": f"{auth.COOKIE_NAME}=garbage.value; other=1"}
    response = make_app(tmp_path, gmail_dir).handle("GET", "/dashboard", headers, b"")
    assert response.status == 200
    assert response.body == page.APP_HTML.encode()


@pytest.mark.parametrize("headers", [{"host": "evil.example.com"}, {"host": "localhost:9999"}, {}])
def test_other_hosts_are_forbidden(tmp_path, gmail_dir, monkeypatch, headers):
    called = []
    monkeypatch.setattr(http, "respond", lambda *a, **kw: called.append(a))
    response = make_app(tmp_path, gmail_dir).handle("GET", "/dashboard", headers, b"")
    assert response.status == 403
    assert response.body == b"Forbidden"
    assert called == []


def test_connections_are_time_bounded(monkeypatch):
    seen = []
    monkeypatch.setattr(local.psycopg, "connect", lambda url, **kw: seen.append((url, kw)))
    local.connect_factory("postgresql://x/y")()
    assert seen == [
        (
            "postgresql://x/y",
            {"connect_timeout": 5, "options": "-c statement_timeout=20000 -c lock_timeout=1000"},
        )
    ]


class FakeServer:
    created = []

    def __init__(self, address, handler):
        FakeServer.created.append((address, handler))

    def serve_forever(self):
        raise KeyboardInterrupt

    def server_close(self):
        pass


def test_main_binds_to_this_computer_and_prints_nothing_secret(tmp_path, gmail_dir, monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    write_token(gmail_dir, "arian_boundera", ARIAN_TOKEN)
    FakeServer.created = []
    monkeypatch.setattr(local, "ThreadingHTTPServer", FakeServer)
    code = local.main(
        ["--port", "8899", "--env-file", str(write_env(tmp_path)), "--gmail-dir", str(gmail_dir)]
    )
    assert code == 0
    assert [address for address, _ in FakeServer.created] == [("127.0.0.1", 8899)]
    out = capsys.readouterr()
    text = out.out + out.err
    assert "http://localhost:8899/dashboard" in text
    assert "Arian's mailbox: Gmail key found" in text
    assert "Eddy's mailbox: no Gmail key file" in text
    assert "only from this computer" in text
    for secret in (DB_URL, "db.example.com", "dbpass", ARIAN_TOKEN, CLIENT_SECRET, CLIENT_ID):
        assert secret not in text


def test_the_handler_reads_a_bounded_body_and_lowercases_headers(tmp_path, gmail_dir):
    import io

    seen = []

    class App:
        def handle(self, method, path, headers, body):
            seen.append((method, path, headers, body))
            return http.Response(200, [("Content-Type", "text/plain")], b"ok")

    handler_class = local.handler_class(App())
    handler = handler_class.__new__(handler_class)
    raw = b"x" * 10000
    handler.rfile = io.BytesIO(raw)
    handler.wfile = io.BytesIO()
    handler.path = "/dashboard?action=refresh"
    handler.request_version = "HTTP/1.1"
    handler.requestline = "POST /dashboard HTTP/1.1"
    handler.command = "POST"
    handler.client_address = ("127.0.0.1", 1)
    from email.message import Message

    message = Message()
    message["Host"] = "localhost:8787"
    message["Content-Length"] = str(len(raw))
    message["X-Dashboard"] = "1"
    handler.headers = message
    handler.do_POST()
    method, path, headers, body = seen[0]
    assert (method, path) == ("POST", "/dashboard?action=refresh")
    assert headers["host"] == "localhost:8787" and headers["x-dashboard"] == "1"
    assert len(body) == http.MAX_BODY_BYTES + 1
    assert handler.wfile.getvalue().endswith(b"ok")
