"""Persistent WSGI API. Three exact routes; no SQL, campaign or admin endpoint."""
from __future__ import annotations

from dataclasses import dataclass
from email.message import Message
from http import HTTPStatus
from io import BytesIO
import json
import logging
import os
from urllib.parse import quote

from outreach_gateway import VERSION
from outreach_gateway.permissions import check_database, require_local_database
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
        keys = {name: env.get(variable, "") for name, variable in KEYS.items()}
        if any(len(value) < 32 for value in keys.values()) or len(set(keys.values())) != len(keys):
            raise ValueError("Three distinct strong gateway credentials are required")
        for name in ("SLACK_SIGNING_SECRET", "SLACK_BOT_TOKEN", "RB2B_WEBHOOK_TOKEN", "LLM_API_KEY", "AI_MODEL"):
            if not env.get(name):
                raise ValueError(f"Missing host configuration: {name}")
        if len(env["RB2B_WEBHOOK_TOKEN"]) < 32:
            raise ValueError("RB2B provider credential is too short")
        databases = {"slack": env.get("DATABASE_URL", ""), "rb2b": env.get("RB2B_DATABASE_URL", "")}
        parsed = [require_local_database(url) for url in databases.values()]
        if parsed[0]["user"] == parsed[1]["user"]:
            raise ValueError("Slack and RB2B require different database roles")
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
            from api import rb2b_webhook, slack_enrich
            handlers = {"slack": slack_enrich.handler, "rb2b": rb2b_webhook.handler}
        self.handlers = {name: type("CapturedHandler", (Capture, handler), {}) for name, handler in handlers.items()}

    def close(self):
        self.pool.close()

    def readiness(self):
        for name, url in self.config.databases.items():
            self.probe(url, name)
        return {"ok": True, "api_version": VERSION, "release": self.config.release,
                "database_roles_restricted": True, "checked": ["slack", "rb2b"]}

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
        if kind is None or env.get("QUERY_STRING"):
            return 404, b'{"error":"not_found"}', "application/json"
        auth = env.get("HTTP_AUTHORIZATION", "")
        if not auth.startswith("Bearer ") or not key_matches(auth[7:], self.config.keys[kind]):
            return 401, b'{"error":"unauthorized"}', "application/json"
        if env.get("REQUEST_METHOD") != ("GET" if kind == "health" else "POST"):
            return 405, b'{"error":"method_not_allowed"}', "application/json"
        if kind == "health":
            try:
                return 200, json.dumps(self.readiness()).encode(), "application/json"
            except Exception as exc:
                logger.warning("Gateway readiness failed type=%s", type(exc).__name__)
                return 503, b'{"ok":false}', "application/json"
        try:
            length = int(env.get("CONTENT_LENGTH", "0"))
        except ValueError:
            length = 0
        if env.get("HTTP_TRANSFER_ENCODING") or not 0 < length <= (65536 if kind == "rb2b" else MAX_BODY):
            return 413, b'{"error":"invalid_body_size"}', "application/json"
        body = env["wsgi.input"].read(length)
        if len(body) != length:
            return 400, b'{"error":"incomplete_body"}', "application/json"
        headers = {"Content-Type": env.get("CONTENT_TYPE", "")}
        if kind == "slack":
            headers.update({"X-Slack-Request-Timestamp": env.get("HTTP_X_SLACK_REQUEST_TIMESTAMP", ""),
                            "X-Slack-Signature": env.get("HTTP_X_SLACK_SIGNATURE", "")})
            legacy_path = "/api/slack_enrich"
        else:
            # The provider token is a header on the public API connection.
            # Only the in-memory legacy adapter sees its original query shape.
            legacy_path = "/api/rb2b_webhook?token=" + quote(env.get("HTTP_X_RB2B_WEBHOOK_TOKEN", ""), safe="")
        handler = self.handlers[kind](body, headers, legacy_path)
        handler.do_POST()
        content_type = dict(handler.response_headers).get("Content-Type", "application/json")
        return handler.status, handler.wfile.getvalue(), content_type
