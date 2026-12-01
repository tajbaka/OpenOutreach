import json
import re
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest

from campaign_dashboard import auth, board, http, page, store
from campaign_dashboard.board import BoardFilters
from campaign_dashboard.scan import ScanResult

PASSWORD = "correct horse battery"
SECRET = "s" * 32
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
ENV = {
    "DASHBOARD_PASSWORD": PASSWORD,
    "DASHBOARD_COOKIE_SECRET": SECRET,
    "DATABASE_URL": "postgresql://x/y",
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


def test_refresh_reports_a_down_database(rec):
    def down():
        raise psycopg.OperationalError("secret detail")

    rec.connect = down
    response = call(rec, "POST", "/dashboard?action=refresh", headers={**cookie_header(), "x-dashboard": "1"})
    assert response.status == 503
    assert jbody(response) == {"error": "database_unavailable"}
    assert rec.scans == []


@pytest.fixture
def ready(monkeypatch):
    calls = []
    monkeypatch.setattr(store, "tables_ready", lambda conn: True)

    def fake_board(conn, filters, now):
        calls.append((filters, now))
        return {"campaigns": [{"id": 1, "name": "C"}], "mailboxes": {}}

    monkeypatch.setattr(board, "build_board", fake_board)
    return calls


def test_signed_out_gets_login_page_and_no_data(rec):
    page_response = call(rec)
    assert page_response.status == 200
    assert b"<form" in page_response.body
    data = call(rec, path="/dashboard?view=board")
    assert data.status == 401
    assert jbody(data) == {"error": "signed_out"}
    assert rec.opened == 0


def test_cookie_in_the_query_string_is_not_accepted(rec):
    value = auth.issue_cookie(SECRET, int(NOW.timestamp()))
    response = call(rec, path=f"/dashboard?view=board&{auth.COOKIE_NAME}={value}")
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


def test_board_route_passes_filters_and_returns_the_board(rec, ready):
    path = "/dashboard?view=board&range=7d&sender=Arian&status=active&campaign=50&icp=aud-a"
    response = call(rec, path=path, headers=cookie_header())
    assert response.status == 200
    assert ready == [(BoardFilters(date_range="7d", sender="Arian", status="active", campaign=50, icp="aud-a"), NOW)]
    assert jbody(response) == {"setup": True, "campaigns": [{"id": 1, "name": "C"}], "mailboxes": {}}


def test_empty_filters_use_defaults(rec, ready):
    call(rec, path="/dashboard?view=board&range=&sender=&status=&campaign=&icp=", headers=cookie_header())
    call(rec, path="/dashboard?view=board", headers=cookie_header())
    assert [filters for filters, _ in ready] == [BoardFilters(), BoardFilters()]


@pytest.mark.parametrize(
    "query",
    [
        "view=board&range=14d",
        "view=board&range=all&status=x",
        "view=board&sender=Bob",
        "view=board&campaign=abc",
        "view=board&campaign=0",
        "view=board&campaign=1234567890",
        "view=board&icp=" + "x" * 161,
        "view=board&icp=a%0Ab",
        "view=board&icp=a%20b",
        "view=board&icp=%2Fx",
    ],
)
def test_bad_filter_values_are_rejected(rec, ready, query):
    response = call(rec, path=f"/dashboard?{query}", headers=cookie_header())
    assert response.status == 400
    assert jbody(response) == {"error": "bad_filter"}
    assert ready == [] and rec.opened == 0


@pytest.mark.parametrize("query", ["view=data", "view=campaign&id=5", "view=other"])
def test_old_and_unknown_views_are_not_found(rec, ready, query):
    assert call(rec, path=f"/dashboard?{query}", headers=cookie_header()).status == 404


def test_missing_tables_report_not_set_up(rec, ready, monkeypatch):
    monkeypatch.setattr(store, "tables_ready", lambda conn: False)
    response = call(rec, path="/dashboard?view=board", headers=cookie_header())
    assert jbody(response) == {"setup": False}
    assert ready == []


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
    response = call(rec, path="/dashboard?view=board", headers=cookie_header())
    assert response.status == 503
    assert jbody(response) == {"error": "database_unavailable"}
    assert b"secret detail" not in response.body


def test_a_cancelled_statement_is_a_503(rec, monkeypatch):
    def slow(conn, filters, now):
        raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")

    monkeypatch.setattr(board, "build_board", slow)
    response = call(rec, path="/dashboard?view=board", headers=cookie_header())
    assert response.status == 503
    assert jbody(response) == {"error": "database_unavailable"}


@pytest.mark.parametrize(
    "bad",
    [{"DASHBOARD_PASSWORD": "short"}, {"DASHBOARD_COOKIE_SECRET": "short"}, {"DATABASE_URL": ""}],
)
def test_unconfigured_dashboard_is_a_503(rec, bad):
    env = {**ENV, **bad}
    for method, path in (("GET", "/dashboard"), ("GET", "/dashboard?view=board"), ("POST", "/dashboard?action=login")):
        response = call(rec, method, path, env=env)
        assert response.status == 503
        assert b"The dashboard is not configured yet." in response.body


def test_every_response_forbids_caching(rec, ready):
    cases = [
        call(rec),
        call(rec, path="/dashboard?view=board"),
        call(rec, "POST", "/dashboard?action=login", body=b"password=nope"),
        call(rec, "POST", "/dashboard?action=login", body=b"password=correct+horse+battery"),
        call(rec, path="/dashboard?view=board", headers=cookie_header()),
        call(rec, path="/dashboard?nothing=1"),
        call(rec, "DELETE", "/dashboard"),
        call(rec, "POST", "/dashboard", body=b"x" * 5000),
        call(rec, env={}),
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


ASSETS = sorted((ROOT / "campaign_dashboard" / "assets").iterdir())


def test_page_inlines_every_asset():
    assert {path.name for path in ASSETS} == {"board.css", "board.html", "board.js"}
    for path in ASSETS:
        if path.suffix != ".html":
            assert path.read_text() in page.APP_HTML


def test_page_copy():
    for text in (
        "not tracked per campaign",
        "The dashboard is not set up yet",
        "(inferred)",
        "Refresh",
        "Last refreshed",
        "more notices remain; press Refresh again",
        "Gmail access needs to be reconnected",
        "last scan failed",
        "How these numbers work",
        "Show as table",
        "Press Refresh to check Gmail for new bounces",
        'view: "board"',
    ):
        assert text in page.APP_HTML
    # the "Last refreshed" line never shows an exception class name
    assert "+ s.error" not in page.APP_HTML
    assert "view=data" not in page.APP_HTML and "view=campaign" not in page.APP_HTML
    for document in (page.APP_HTML, page.LOGIN_HTML):
        # the SVG namespace is an identifier for createElementNS, never fetched
        assert not re.search(r"https?://", document.replace('"http://www.w3.org/2000/svg"', ""))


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
    ):
        assert text in page.APP_HTML


@pytest.mark.parametrize("name", ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval", "new Function"])
def test_page_never_builds_markup_from_data(name):
    for document in (page.APP_HTML, page.LOGIN_HTML, *(path.read_text() for path in ASSETS)):
        assert name not in document


def test_page_loads_nothing_from_elsewhere():
    for document in (page.APP_HTML, *(path.read_text() for path in ASSETS)):
        assert "<link" not in document and "src=" not in document and "@import" not in document


def test_vercel_config_carries_nothing_for_the_dashboard():
    config = json.loads((ROOT / "vercel.json").read_text())
    assert "rewrites" not in config
    assert "schedules" not in config
    assert not [name for name in config["functions"] if "dashboard" in name]
    assert {"api/slack_enrich.py", "api/rb2b_webhook.py"} <= set(config["functions"])
