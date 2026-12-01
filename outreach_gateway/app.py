"""Persistent scoped HTTP API; no SQL, campaign or admin endpoint."""
from __future__ import annotations

from dataclasses import dataclass
from email.message import Message
from http import HTTPStatus
from io import BytesIO
import json
import logging
import os

from outreach_gateway import VERSION
from outreach_gateway.permissions import DATABASE_VARS, check_database, require_local_database
from outreach_gateway.relay import KEYS, MAX_BODY, ROUTES, key_matches
from outreach_gateway.runtime import BackgroundBusy, BackgroundPool, Batch

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Config:
    keys: dict
    databases: dict
    release: str = "unversioned"

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        if env.get("OUTREACH_GATEWAY_MODE") != "origin":
            raise ValueError("The host API requires origin mode")
        enabled = {"slack", "health"}
        for name in ("social", "status"):
            if env.get(KEYS[name]) or env.get(DATABASE_VARS[name]):
                enabled.add(name)
        keys = {name: env.get(KEYS[name], "") for name in enabled}
        if any(len(value) < 32 for value in keys.values()) or len(set(keys.values())) != len(keys):
            raise ValueError("Each enabled scope requires a distinct strong gateway credential")
        for name in ("SLACK_SIGNING_SECRET", "SLACK_BOT_TOKEN", "LLM_API_KEY", "AI_MODEL"):
            if not env.get(name):
                raise ValueError(f"Missing host configuration: {name}")
        databases = {name: env.get(variable, "") for name, variable in DATABASE_VARS.items() if name in enabled}
        parsed = [require_local_database(url) for url in databases.values()]
        if len({p["user"] for p in parsed}) != len(parsed):
            raise ValueError("Each integration requires a separate database role")
        if len({(p.get("host"), p.get("port", "5432"), p["dbname"]) for p in parsed}) != 1:
            raise ValueError("Integration roles must use the same local database")
        return cls(keys, databases, env.get("OUTREACH_GATEWAY_RELEASE", "unversioned"))


class Capture:
    """Adapt an existing BaseHTTPRequestHandler without a socket or access log."""
    _gateway_origin = True
    def __init__(self, body, headers, path):
        self.path = path
        self.command = "POST"
        self.headers = Message()
        for name, value in headers.items():
            self.headers[name] = value
        self.headers["Content-Length"] = str(len(body))
        self.rfile, self.wfile = BytesIO(body), BytesIO()
        self.status, self.response_headers = 500, []

    def send_response(self, status, message=None):
        self.status = status

    def send_header(self, name, value):
        self.response_headers.append((name, str(value)))

    def end_headers(self):
        pass

    def log_message(self, *args):
        pass


class Response:
    def __init__(self, body, batch):
        self.body, self.batch = body, batch

    def __iter__(self):
        try:
            yield self.body
        finally:
            self.close()

    def close(self):
        # Also called by the WSGI server if the client disconnects after ACK.
        self.batch.start()


class App:
    def __init__(self, config, handlers=None, probe=check_database):
        self.config, self.probe = config, probe
        self.pool = BackgroundPool()
        if handlers is None:
            from api import slack_enrich
            handlers = {"slack": slack_enrich.handler}
        self.handlers = {name: type("CapturedHandler", (Capture, handler), {}) for name, handler in handlers.items()}

    def close(self):
        self.pool.close()

    def readiness(self):
        for name, url in self.config.databases.items():
            self.probe(url, name)
        return {"ok": True, "api_version": VERSION, "release": self.config.release,
                "database_roles_restricted": True, "checked": sorted(self.config.databases)}

    def __call__(self, env, start_response):
        batch = Batch(self.pool)
        status, content_type = 500, "application/json"
        body = b'{"error":"gateway_error"}'
        try:
            with batch:
                status, body, content_type = self.dispatch(env)
        except BackgroundBusy:
            status, body = 503, b'{"error":"gateway_busy"}'
        except Exception as exc:
            logger.error("Gateway request failed type=%s", type(exc).__name__)
        if status >= 400:
            batch.cancel()
        start_response(f"{status} {HTTPStatus(status).phrase}", [
            ("Content-Type", content_type), ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
        ])
        return Response(body, batch)

    def dispatch(self, env):
        path = env.get("PATH_INFO", "")
        kind = next((name for name, route in ROUTES.items() if route == path), None)
        if kind is None or kind not in self.config.keys or env.get("QUERY_STRING"):
            return 404, b'{"error":"not_found"}', "application/json"
        auth = env.get("HTTP_AUTHORIZATION", "")
        if not auth.startswith("Bearer ") or not key_matches(auth[7:], self.config.keys[kind]):
            return 401, b'{"error":"unauthorized"}', "application/json"
        if env.get("REQUEST_METHOD") != ("GET" if kind in {"health", "status"} else "POST"):
            return 405, b'{"error":"method_not_allowed"}', "application/json"
        if kind == "health":
            try:
                return 200, json.dumps(self.readiness()).encode(), "application/json"
            except Exception as exc:
                logger.warning("Gateway readiness failed type=%s", type(exc).__name__)
                return 503, b'{"ok":false}', "application/json"
        if kind == "status":
            from outreach_gateway.status import handle
            try:
                return 200, json.dumps(handle(self.config.databases[kind])).encode(), "application/json"
            except Exception as exc:
                logger.warning("Heartbeat read failed type=%s", type(exc).__name__)
                return 503, b'{"error":"heartbeat_unavailable"}', "application/json"
        try:
            length = int(env.get("CONTENT_LENGTH", "0"))
        except ValueError:
            length = 0
        if env.get("HTTP_TRANSFER_ENCODING") or not 0 < length <= MAX_BODY:
            return 413, b'{"error":"invalid_body_size"}', "application/json"
        body = env["wsgi.input"].read(length)
        if len(body) != length:
            return 400, b'{"error":"incomplete_body"}', "application/json"
        if kind == "social":
            from outreach_gateway.social import handle, InvalidRequest, PayloadConflict
            if env.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower() != "application/json":
                return 415, b'{"error":"json_required"}', "application/json"
            try:
                result = handle(self.config.databases[kind], json.loads(body))
                return 200, json.dumps(result).encode(), "application/json"
            except PayloadConflict:
                return 409, b'{"error":"reference_payload_conflict"}', "application/json"
            except (InvalidRequest, json.JSONDecodeError, UnicodeError):
                return 400, b'{"error":"invalid_request"}', "application/json"
            except Exception as exc:
                logger.warning("Social queue operation failed type=%s", type(exc).__name__)
                return 503, b'{"error":"queue_unavailable","outcome":"unknown"}', "application/json"
        headers = {"Content-Type": env.get("CONTENT_TYPE", "")}
        headers.update({"X-Slack-Request-Timestamp": env.get("HTTP_X_SLACK_REQUEST_TIMESTAMP", ""),
                        "X-Slack-Signature": env.get("HTTP_X_SLACK_SIGNATURE", "")})
        handler = self.handlers[kind](body, headers, "/api/slack_enrich")
        handler.do_POST()
        content_type = dict(handler.response_headers).get("Content-Type", "application/json")
        return handler.status, handler.wfile.getvalue(), content_type
