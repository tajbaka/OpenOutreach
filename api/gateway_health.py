"""Authenticated, read-only Vercel -> gateway -> PostgreSQL readiness probe."""
from http.server import BaseHTTPRequestHandler
import os

from outreach_gateway.relay import forward, key_matches, reply


class handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.split("?", 1)[0] != "/api/gateway_health" or "?" in self.path:
            reply(self, 404, b"not found")
            return
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or not key_matches(auth[7:], os.environ.get("OUTREACH_GATEWAY_HEALTH_KEY", "")):
            reply(self, 401, b"unauthorized")
            return
        if os.environ.get("OUTREACH_GATEWAY_MODE") != "relay":
            reply(self, 503)
            return
        forward(self, "health", b"")
