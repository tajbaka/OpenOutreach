"""Serve the campaign dashboard on this computer only. No Django.

Run with `.venv/bin/python -m campaign_dashboard.local`. The database address comes
from the environment or the local `.env`; the Gmail keys come from the token files
already on this computer, which are only read, never written. The server listens on
127.0.0.1 and answers only requests addressed to localhost on its own port, so it
signs every request in itself and the person never sees a login page. Nothing
secret is printed.
"""

import argparse
import json
import os
import secrets
import sys
from collections.abc import Mapping
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg
from dotenv import dotenv_values

from campaign_dashboard import auth, config, http

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PORT = 8787
_MAILBOX_NAMES = {"arian_boundera": "Arian's mailbox", "eddy_boundera": "Eddy's mailbox"}
_TOKEN_FIELDS = ("client_id", "client_secret", "refresh_token")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _read_token(path: Path) -> dict[str, str] | None:
    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        return None
    values = {name: data.get(name) for name in _TOKEN_FIELDS}
    if not all(isinstance(value, str) and value for value in values.values()):
        return None
    return values


def build_env(env_file: Path, gmail_dir: Path, environ: Mapping[str, str]) -> dict[str, str]:
    database_url = environ.get("DATABASE_URL", "")
    if not database_url and env_file.is_file():
        database_url = dotenv_values(env_file).get("DATABASE_URL") or ""
    if not database_url:
        raise SystemExit(f"DATABASE_URL is not set in the environment or in {env_file}.")

    env = {
        "DATABASE_URL": database_url,
        "DASHBOARD_PASSWORD": secrets.token_urlsafe(32),
        "DASHBOARD_COOKIE_SECRET": secrets.token_urlsafe(32),
    }
    for box in config.MAILBOXES.values():
        token = _read_token(gmail_dir / f"{box.key}-token.json")
        if token is None:
            continue
        known_client = env.get("GMAIL_READONLY_CLIENT_ID")
        if known_client is not None and known_client != token["client_id"]:
            raise SystemExit("The two mailboxes' Gmail token files use different OAuth clients.")
        env["GMAIL_READONLY_CLIENT_ID"] = token["client_id"]
        env["GMAIL_READONLY_CLIENT_SECRET"] = token["client_secret"]
        env[box.token_env] = token["refresh_token"]
    return env


def connect_factory(database_url: str):
    def connect():
        # a cancelled statement is a psycopg.OperationalError, which the router answers with 503
        return psycopg.connect(
            database_url,
            connect_timeout=5,
            options="-c statement_timeout=20000 -c lock_timeout=1000",
        )

    return connect


class LocalApp:
    def __init__(self, env: dict, connect, port: int, clock=_utc_now):
        self._env = env
        self._connect = connect
        self._clock = clock
        self._hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}

    def handle(self, method: str, path: str, headers: dict[str, str], body: bytes) -> http.Response:
        # an exact Host check stops other web pages reaching this server through DNS rebinding
        if headers.get("host") not in self._hosts:
            return http._text(403, "Forbidden")
        now = self._clock()
        cookie = auth.issue_cookie(self._env["DASHBOARD_COOKIE_SECRET"], int(now.timestamp()))
        signed_in = {**headers, "cookie": f"{auth.COOKIE_NAME}={cookie}"}
        return http.respond(method, path, signed_in, body, env=self._env, connect=self._connect, now=now)


def handler_class(app: LocalApp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _serve(self, method: str) -> None:
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            body = self.rfile.read(min(size, http.MAX_BODY_BYTES + 1)) if size > 0 else b""
            headers = {name.lower(): value for name, value in self.headers.items()}
            response = app.handle(method, self.path, headers, body)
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

    return Handler


def _report_error(request, client_address) -> None:
    # the default prints a traceback, whose messages may carry data: print the class only
    print(f"A dashboard request failed: {type(sys.exc_info()[1]).__name__}", file=sys.stderr)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m campaign_dashboard.local",
        description="Serve the campaign dashboard on this computer only.",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--env-file", type=Path, default=REPO_ROOT / ".env")
    parser.add_argument("--gmail-dir", type=Path, default=REPO_ROOT / "data" / "gmail")
    args = parser.parse_args(argv)

    env = build_env(args.env_file, args.gmail_dir, os.environ)
    app = LocalApp(env, connect_factory(env["DATABASE_URL"]), args.port)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_class(app))
    server.handle_error = _report_error

    lines = ["", f"  Campaign dashboard: http://localhost:{args.port}/dashboard"]
    for box in config.MAILBOXES.values():
        found = "Gmail key found" if box.token_env in env else "no Gmail key file"
        lines.append(f"  {_MAILBOX_NAMES[box.key]}: {found}")
    lines += ["  Reachable only from this computer. Press Ctrl-C to stop.", ""]
    print("\n".join(lines), flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
