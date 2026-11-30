"""Campaign analytics dashboard: password-protected page and JSON views.

Thin Vercel adapter; all logic lives in campaign_dashboard.http. Never log the
request path or body.
"""

import os
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler

import psycopg

from campaign_dashboard.http import MAX_BODY_BYTES, respond


_STATEMENT_TIMEOUT_MS = 20_000
_LOCK_TIMEOUT_MS = 1_000


def _connect():
    # a cancelled statement is a psycopg.OperationalError, which the router answers with 503
    return psycopg.connect(
        os.environ["DATABASE_URL"],
        connect_timeout=5,
        options=f"-c statement_timeout={_STATEMENT_TIMEOUT_MS} -c lock_timeout={_LOCK_TIMEOUT_MS}",
    )


class handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _serve(self, method: str):
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        body = self.rfile.read(min(max(size, 0), MAX_BODY_BYTES + 1)) if method == "POST" else b""
        headers = {key.lower(): value for key, value in self.headers.items()}
        response = respond(
            method,
            self.path,
            headers,
            body,
            env=os.environ,
            connect=_connect,
            now=datetime.now(timezone.utc),
        )
        self.send_response(response.status)
        for name, value in response.headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(response.body)))
        self.end_headers()
        self.wfile.write(response.body)

    def do_GET(self):
        self._serve("GET")

    def do_POST(self):
        self._serve("POST")
