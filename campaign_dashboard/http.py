"""Request router for the dashboard and its scheduled scan. No web framework, no Django.

Everything except the login page needs a valid signed cookie. The cookie is read only
from the request's cookie header. Unexpected exceptions are not caught here: the
platform answers 500 and nothing from the exception reaches a response body.
"""

import dataclasses
import json
import time
from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit

import psycopg

from campaign_dashboard import auth, metrics, page, store
from campaign_dashboard.scan import scan_all

MAX_BODY_BYTES = 4096
NOT_CONFIGURED = "The dashboard is not configured yet."
_DAYS = {"30": 30, "90": 90, "365": 365, "all": None}
_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)
_BASE_HEADERS = [
    ("Cache-Control", "no-store"),
    ("X-Robots-Tag", "noindex"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Content-Type-Options", "nosniff"),
]


@dataclasses.dataclass
class Response:
    status: int
    headers: list[tuple[str, str]]
    body: bytes


def _make(status: int, content_type: str, body: bytes, extra: list[tuple[str, str]] | None = None) -> Response:
    headers = [("Content-Type", content_type), *_BASE_HEADERS, *(extra or [])]
    return Response(status, headers, body)


def _json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def _json(status: int, payload: dict) -> Response:
    body = json.dumps(payload, default=_json_default).encode("utf-8")
    return _make(status, "application/json; charset=utf-8", body)


def _html(status: int, document: str) -> Response:
    return _make(status, "text/html; charset=utf-8", document.encode("utf-8"), [("Content-Security-Policy", _CSP)])


def _text(status: int, text: str) -> Response:
    return _make(status, "text/plain; charset=utf-8", text.encode("utf-8"))


def _cookie_value(header: str) -> str:
    for part in header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == auth.COOKIE_NAME:
            return value
    return ""


def _first(query: dict[str, list[str]], key: str, default: str) -> str:
    values = query.get(key)
    return values[0] if values and values[0] != "" else default


def _schema_ready(connect) -> bool:
    with connect() as conn:
        return store.tables_ready(conn)


def _results_json(results) -> list[dict]:
    return [dataclasses.asdict(r) for r in results]


def respond(
    method: str,
    path: str,
    headers: dict[str, str],
    body: bytes,
    *,
    env,
    connect,
    now: datetime,
    sleep=time.sleep,
    scan=scan_all,
) -> Response:
    password = env.get("DASHBOARD_PASSWORD", "")
    secret = env.get("DASHBOARD_COOKIE_SECRET", "")
    if (
        len(password) < auth.MIN_PASSWORD_LENGTH
        or len(secret) < auth.MIN_COOKIE_SECRET_LENGTH
        or not env.get("DATABASE_URL")
    ):
        return _text(503, NOT_CONFIGURED)
    if len(body) > MAX_BODY_BYTES:
        return _json(413, {"error": "body_too_large"})

    query = parse_qs(urlsplit(path).query, keep_blank_values=True)
    unix_now = int(now.timestamp())
    signed_in = auth.cookie_valid(_cookie_value(headers.get("cookie", "")), secret, unix_now)

    action = query.get("action", [""])[0]
    view = query.get("view", [""])[0]
    if not query:
        route = "page"
    elif set(query) == {"action"} and action in ("login", "refresh"):
        route = action
    elif "action" not in query and view in ("data", "campaign"):
        route = view
    else:
        return _json(404, {"error": "not_found"})

    expected_method = "POST" if route in ("login", "refresh") else "GET"
    if method != expected_method:
        return _json(405, {"error": "method_not_allowed"})

    if route == "page":
        return _html(200, page.APP_HTML if signed_in else page.LOGIN_HTML)

    if route == "login":
        form = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        if auth.password_ok(form.get("password", [""])[0], password):
            cookie = (
                f"{auth.COOKIE_NAME}={auth.issue_cookie(secret, unix_now)}; Max-Age={auth.COOKIE_MAX_AGE}; "
                "Path=/; HttpOnly; Secure; SameSite=Strict"
            )
            return _make(303, "text/plain; charset=utf-8", b"", [("Location", "/dashboard"), ("Set-Cookie", cookie)])
        sleep(1)
        return _html(401, page.LOGIN_FAILED_HTML)

    if not signed_in:
        return _json(401, {"error": "signed_out"})

    if route == "refresh":
        if headers.get("x-dashboard") != "1":
            return _json(400, {"error": "missing_header"})
        try:
            if not _schema_ready(connect):
                return _json(200, {"setup": False})
            results = scan(connect, trigger="button", env=env, now=now)
        except psycopg.OperationalError:
            return _json(503, {"error": "database_unavailable"})
        return _json(200, {"results": _results_json(results)})

    if route == "campaign":
        raw_id = query.get("id", [""])[0]
        if not (raw_id.isascii() and raw_id.isdigit()) or len(raw_id) > 9:
            return _json(400, {"error": "bad_id"})
        try:
            with connect() as conn:
                detail = metrics.campaign_detail(conn, int(raw_id))
        except psycopg.OperationalError:
            return _json(503, {"error": "database_unavailable"})
        if detail is None:
            return _json(404, {"error": "not_found"})
        return _json(200, detail)

    sender = _first(query, "sender", "all")
    status = _first(query, "status", "all")
    days_raw = _first(query, "days", "90")
    if sender not in metrics.SENDERS or status not in metrics.STATUSES or days_raw not in _DAYS:
        return _json(400, {"error": "bad_filter"})
    try:
        with connect() as conn:
            if not store.tables_ready(conn):
                return _json(200, {"setup": False})
            campaigns = metrics.list_campaigns(conn, sender=sender, status=status, days=_DAYS[days_raw], now=now)
            mailboxes = store.last_scans(conn)
    except psycopg.OperationalError:
        return _json(503, {"error": "database_unavailable"})
    return _json(
        200,
        {"setup": True, "schedule": page.SCHEDULE_LABEL, "mailboxes": mailboxes, "campaigns": campaigns},
    )


def respond_cron(headers: dict[str, str], *, env, connect, now: datetime, scan=scan_all) -> Response:
    if not auth.cron_authorized(headers.get("authorization", ""), env.get("CRON_SECRET", "")):
        return _json(401, {"error": "unauthorized"})
    if not env.get("DATABASE_URL"):
        return _json(503, {"error": "not_configured"})
    try:
        if not _schema_ready(connect):
            return _json(200, {"setup": False})
        results = scan(connect, trigger="schedule", env=env, now=now)
    except psycopg.OperationalError:
        return _json(503, {"error": "database_unavailable"})
    counts = ("mailbox", "status", "listed", "fetched", "stored", "matched", "skipped")
    return _json(200, {"results": [{k: v for k, v in r.items() if k in counts} for r in _results_json(results)]})
