import json
import re
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest

from campaign_dashboard import auth, http, metrics, page, store
from campaign_dashboard.scan import ScanResult

PASSWORD = "correct horse battery"
SECRET = "s" * 32
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
ENV = {
    "DASHBOARD_PASSWORD": PASSWORD,
    "DASHBOARD_COOKIE_SECRET": SECRET,
    "DATABASE_URL": "postgresql://x/y",
    "CRON_SECRET": "k" * 20,
}
ROOT = Path(__file__).resolve().parents[2]


class FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Recorder:
    def __init__(self):
        self.opened = 0
        self.slept = []
        self.scans = []

    def connect(self):
        self.opened += 1
        return FakeConn()

    def sleep(self, seconds):
        self.slept.append(seconds)

    def scan(self, connect, **kwargs):
        self.scans.append(kwargs)
        return [ScanResult("arian_boundera", "ok", stored=2)]


@pytest.fixture
def rec():
    return Recorder()


def cookie_header():
    return {"cookie": f"{auth.COOKIE_NAME}={auth.issue_cookie(SECRET, int(NOW.timestamp()))}"}


def call(rec, method="GET", path="/dashboard", headers=None, body=b"", env=ENV):
    return http.respond(
        method,
        path,
        headers or {},
        body,
        env=env,
        connect=rec.connect,
        now=NOW,
        sleep=rec.sleep,
        scan=lambda connect, **kw: rec.scan(connect, **kw),
    )


def jbody(response):
    return json.loads(response.body)


def header(response, name):
    return [v for k, v in response.headers if k.lower() == name.lower()]


@pytest.fixture(autouse=True)
def tables_exist(monkeypatch):
    monkeypatch.setattr(store, "tables_ready", lambda conn: True)


def test_refresh_with_missing_tables_reports_not_set_up(rec, monkeypatch):
    monkeypatch.setattr(store, "tables_ready", lambda conn: False)
    response = call(rec, "POST", "/dashboard?action=refresh", headers={**cookie_header(), "x-dashboard": "1"})
    assert response.status == 200
    assert jbody(response) == {"setup": False}
    assert rec.scans == []


def test_cron_with_missing_tables_reports_not_set_up(rec, monkeypatch):
    monkeypatch.setattr(store, "tables_ready", lambda conn: False)
    seen = []
    response = http.respond_cron(
        {"authorization": "Bearer " + "k" * 20},
        env=ENV,
        connect=rec.connect,
        now=NOW,
        scan=lambda connect, **kw: seen.append(kw),
    )
    assert response.status == 200
    assert jbody(response) == {"setup": False}
    assert seen == []


def test_refresh_and_cron_report_a_down_database(rec):
    def down():
        raise psycopg.OperationalError("secret detail")

    rec.connect = down
    refresh = call(rec, "POST", "/dashboard?action=refresh", headers={**cookie_header(), "x-dashboard": "1"})
    cron = http.respond_cron(
        {"authorization": "Bearer " + "k" * 20}, env=ENV, connect=down, now=NOW, scan=rec.scan
    )
    for response in (refresh, cron):
        assert response.status == 503
        assert jbody(response) == {"error": "database_unavailable"}
    assert rec.scans == []


@pytest.fixture
def ready(monkeypatch):
    calls = []
    monkeypatch.setattr(store, "tables_ready", lambda conn: True)
    monkeypatch.setattr(store, "last_scans", lambda conn: {"arian_boundera": {"finished_at": NOW}})

    def fake_list(conn, **kwargs):
        calls.append(kwargs)
        return [{"id": 1, "name": "C"}]

    monkeypatch.setattr(metrics, "list_campaigns", fake_list)
    return calls


def test_signed_out_gets_login_page_and_no_data(rec):
    page_response = call(rec)
    assert page_response.status == 200
    assert b"<form" in page_response.body
    data = call(rec, path="/dashboard?view=data")
    assert data.status == 401
    assert jbody(data) == {"error": "signed_out"}
    assert rec.opened == 0


def test_cookie_in_the_query_string_is_not_accepted(rec):
    value = auth.issue_cookie(SECRET, int(NOW.timestamp()))
    response = call(rec, path=f"/dashboard?view=data&{auth.COOKIE_NAME}={value}")
    assert response.status == 401


def test_signed_in_gets_the_app(rec):
    response = call(rec, headers=cookie_header())
    assert response.status == 200
    assert response.body == page.APP_HTML.encode()


def test_login_sets_a_strict_http_only_cookie(rec):
    response = call(rec, "POST", "/dashboard?action=login", body=b"password=correct+horse+battery")
    assert response.status == 303
    assert header(response, "Location") == ["/dashboard"]
    cookie = header(response, "Set-Cookie")[0]
    for part in ("HttpOnly", "Secure", "SameSite=Strict", "Max-Age=604800", "Path=/"):
        assert part in cookie
    value = cookie.split(";")[0].split("=", 1)[1]
    assert auth.cookie_valid(value, SECRET, int(NOW.timestamp()))


def test_wrong_password_waits_and_sets_no_cookie(rec):
    response = call(rec, "POST", "/dashboard?action=login", body=b"password=nope")
    assert response.status == 401
    assert rec.slept == [1]
    assert header(response, "Set-Cookie") == []
    assert b"<form" in response.body


def test_data_route_passes_filters_and_returns_campaigns(rec, ready):
    response = call(rec, path="/dashboard?view=data&sender=Arian&status=active&days=30", headers=cookie_header())
    assert response.status == 200
    assert ready == [{"sender": "Arian", "status": "active", "days": 30, "now": NOW}]
    body = jbody(response)
    assert body["setup"] is True
    assert body["schedule"] == page.SCHEDULE_LABEL
    assert body["mailboxes"] == {"arian_boundera": {"finished_at": NOW.isoformat()}}
    assert body["campaigns"] == [{"id": 1, "name": "C"}]


def test_empty_filters_use_defaults(rec, ready):
    call(rec, path="/dashboard?view=data&sender=&status=&days=", headers=cookie_header())
    assert ready[0]["sender"] == "all" and ready[0]["status"] == "all" and ready[0]["days"] == 90


def test_days_all_means_no_window(rec, ready):
    call(rec, path="/dashboard?view=data&days=all", headers=cookie_header())
    assert ready[0]["days"] is None


@pytest.mark.parametrize(
    "query", ["view=data&days=7", "view=data&status=x", "view=data&sender=Bob", "view=campaign&id=abc"]
)
def test_bad_filter_values_are_rejected(rec, ready, query):
    assert call(rec, path=f"/dashboard?{query}", headers=cookie_header()).status == 400


def test_missing_tables_report_not_set_up(rec, ready, monkeypatch):
    monkeypatch.setattr(store, "tables_ready", lambda conn: False)
    response = call(rec, path="/dashboard?view=data", headers=cookie_header())
    assert jbody(response) == {"setup": False}
    assert ready == []


def test_campaign_detail_and_unknown_campaign(rec, monkeypatch):
    monkeypatch.setattr(metrics, "campaign_detail", lambda conn, cid: {"id": cid} if cid == 5 else None)
    assert jbody(call(rec, path="/dashboard?view=campaign&id=5", headers=cookie_header())) == {"id": 5}
    assert call(rec, path="/dashboard?view=campaign&id=6", headers=cookie_header()).status == 404


def test_refresh_needs_cookie_and_header(rec):
    path = "/dashboard?action=refresh"
    assert call(rec, "POST", path).status == 401
    assert call(rec, "POST", path, headers=cookie_header()).status == 400
    assert rec.scans == []
    response = call(rec, "POST", path, headers={**cookie_header(), "x-dashboard": "1"})
    assert response.status == 200
    assert rec.scans == [{"trigger": "button", "env": ENV, "now": NOW}]
    assert jbody(response)["results"][0]["stored"] == 2


def test_refresh_reports_a_mailbox_that_needs_reconnecting(rec):
    rec.scan = lambda connect, **kw: [
        ScanResult("arian_boundera", "ok", stored=1),
        ScanResult("eddy_boundera", "error", error="GmailAuthError"),
    ]
    response = call(rec, "POST", "/dashboard?action=refresh", headers={**cookie_header(), "x-dashboard": "1"})
    assert response.status == 200
    assert [(r["status"], r["error"]) for r in jbody(response)["results"]] == [("ok", ""), ("error", "GmailAuthError")]


def test_database_down_is_a_503(rec):
    def down():
        raise psycopg.OperationalError("secret detail")

    rec.connect = down
    response = call(rec, path="/dashboard?view=data", headers=cookie_header())
    assert response.status == 503
    assert jbody(response) == {"error": "database_unavailable"}
    assert b"secret detail" not in response.body


def test_a_cancelled_statement_is_a_503(rec, monkeypatch):
    def slow(conn, **kwargs):
        raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")

    monkeypatch.setattr(metrics, "list_campaigns", slow)
    response = call(rec, path="/dashboard?view=data", headers=cookie_header())
    assert response.status == 503
    assert jbody(response) == {"error": "database_unavailable"}


@pytest.mark.parametrize("module_name", ["api.dashboard", "api.dashboard_cron"])
def test_function_connections_are_time_bounded(monkeypatch, module_name):
    import importlib

    module = importlib.import_module(module_name)
    seen = []
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    monkeypatch.setattr(module.psycopg, "connect", lambda url, **kw: seen.append((url, kw)))
    module._connect()
    assert seen == [
        (
            "postgresql://x/y",
            {"connect_timeout": 5, "options": "-c statement_timeout=20000 -c lock_timeout=1000"},
        )
    ]


@pytest.mark.parametrize(
    "bad",
    [{"DASHBOARD_PASSWORD": "short"}, {"DASHBOARD_COOKIE_SECRET": "short"}, {"DATABASE_URL": ""}],
)
def test_unconfigured_dashboard_is_a_503(rec, bad):
    env = {**ENV, **bad}
    for method, path in (("GET", "/dashboard"), ("GET", "/dashboard?view=data"), ("POST", "/dashboard?action=login")):
        response = call(rec, method, path, env=env)
        assert response.status == 503
        assert b"The dashboard is not configured yet." in response.body


def test_every_response_forbids_caching(rec, ready):
    cases = [
        call(rec),
        call(rec, path="/dashboard?view=data"),
        call(rec, "POST", "/dashboard?action=login", body=b"password=nope"),
        call(rec, "POST", "/dashboard?action=login", body=b"password=correct+horse+battery"),
        call(rec, path="/dashboard?view=data", headers=cookie_header()),
        call(rec, path="/dashboard?nothing=1"),
        call(rec, "DELETE", "/dashboard"),
        call(rec, "POST", "/dashboard", body=b"x" * 5000),
        call(rec, env={}),
        http.respond_cron({}, env=ENV, connect=rec.connect, now=NOW, scan=rec.scan),
    ]
    for response in cases:
        assert header(response, "Cache-Control") == ["no-store"]
        assert header(response, "X-Robots-Tag") == ["noindex"]
        assert header(response, "Referrer-Policy") == ["no-referrer"]
        assert header(response, "X-Content-Type-Options") == ["nosniff"]


def test_routing_errors(rec):
    assert call(rec, path="/dashboard?nothing=1").status == 404
    assert call(rec, "POST", "/dashboard").status == 405
    assert call(rec, "GET", "/dashboard?action=login").status == 405
    assert call(rec, "POST", "/dashboard", body=b"x" * 4097).status == 413


def test_html_responses_carry_a_strict_content_security_policy(rec):
    for response in (call(rec), call(rec, headers=cookie_header())):
        assert header(response, "Content-Security-Policy") == [
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        ]


def test_cron_requires_the_secret_and_runs_a_scheduled_scan(rec):
    for headers in ({}, {"authorization": "Bearer wrong-secret-value"}):
        assert http.respond_cron(headers, env=ENV, connect=rec.connect, now=NOW, scan=rec.scan).status == 401
    assert rec.scans == []
    seen = []

    def scan(connect, **kw):
        seen.append(kw)
        return [ScanResult("a", "error", error="GmailAuthError", stored=3)]

    response = http.respond_cron(
        {"authorization": "Bearer " + "k" * 20}, env=ENV, connect=rec.connect, now=NOW, scan=scan
    )
    assert response.status == 200
    assert seen[0]["trigger"] == "schedule"
    assert jbody(response) == {
        "results": [
            {"mailbox": "a", "status": "error", "listed": 0, "fetched": 0, "stored": 3, "matched": 0, "skipped": 0}
        ]
    }


def test_page_copy():
    for text in (
        "not tracked per campaign",
        "The dashboard is not set up yet",
        "inferred",
        "Refresh",
        "Last refreshed",
        "more notices remain; press Refresh again",
        "Gmail access needs to be reconnected",
        "last scan failed",
    ):
        assert text in page.APP_HTML
    # the "Last refreshed" line never shows an exception class name
    assert "+ s.error" not in page.APP_HTML
    for document in (page.APP_HTML, page.LOGIN_HTML):
        assert not re.search(r"https?://", document)


def test_page_uses_plain_language_labels():
    for text in (
        "No such mailbox",
        "Blocked by the recipient's server",
        "Mail loop at the recipient's server",
        "Mailbox full",
        "Server unreachable",
        "Other",
        "Bounced",
        "Delayed",
        "exact email",
        "same thread",
        "matched by address only",
        "LinkedIn invite",
        "LinkedIn follow-up",
        "Arian's mailbox",
        "Eddy's mailbox",
        "Could not load this section. Open it again to retry.",
    ):
        assert text in page.APP_HTML


def test_page_never_builds_markup_from_data():
    for document in (page.APP_HTML, page.LOGIN_HTML):
        for banned in ("innerHTML", "insertAdjacentHTML", "document.write", "eval"):
            assert banned not in document


def test_vercel_config_routes_and_schedules_the_dashboard():
    config = json.loads((ROOT / "vercel.json").read_text())
    assert config["functions"]["api/dashboard.py"] == {"maxDuration": 300}
    assert config["functions"]["api/dashboard_cron.py"] == {"maxDuration": 300}
    assert config["rewrites"] == [{"source": "/dashboard", "destination": "/api/dashboard"}]
    assert config["schedules"] == {
        "bounce-scan": {"schedule": "7 * * * *", "path": "/api/dashboard_cron", "requestMethod": "GET"}
    }
    assert {"api/slack_enrich.py", "api/rb2b_webhook.py"} <= set(config["functions"])
