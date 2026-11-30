"""Hourly Gmail bounce scan, called by the Vercel schedule with a bearer secret.

Thin Vercel adapter; all logic lives in campaign_dashboard.http. Never log the
request path.
"""

import os
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler

import psycopg

from campaign_dashboard.http import respond_cron


def _connect():
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5)


class handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        headers = {key.lower(): value for key, value in self.headers.items()}
        response = respond_cron(headers, env=os.environ, connect=_connect, now=datetime.now(timezone.utc))
        self.send_response(response.status)
        for name, value in response.headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(response.body)))
        self.end_headers()
        self.wfile.write(response.body)
