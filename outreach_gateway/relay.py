"""Vercel-side forwarding. Explicit relay mode never falls back to PostgreSQL."""
from __future__ import annotations

import hmac
import os
from urllib.parse import urlsplit

import httpx

ROUTES = {"slack": "/v1/slack/interactions", "rb2b": "/v1/rb2b/intake", "health": "/v1/health"}
KEYS = {name: f"OUTREACH_GATEWAY_{name.upper()}_KEY" for name in ROUTES}
MAX_BODY = 512 * 1024
MAX_RESPONSE = 1024 * 1024


def key_matches(value, expected):
    return bool(len(expected) >= 32 and hmac.compare_digest(value.encode(), expected.encode()))


def reply(handler, status, body=b"gateway unavailable", content_type="text/plain; charset=utf-8"):
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def origin_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
            or parsed.port not in {None, 443, 8443, 10000}):
        raise ValueError("Gateway requires an HTTPS origin without credentials, path or query")
    return value.rstrip("/")


def forward(handler, kind, body, provider_headers=None, *, environ=None):
    env = os.environ if environ is None else environ
    try:
        url = origin_url(env.get("OUTREACH_GATEWAY_URL", ""))
        key = env.get(KEYS[kind], "")
        if len(key) < 32:
            raise ValueError("Missing scoped key")
    except (ValueError, KeyError):
        reply(handler, 503)
        return
    headers = {"Authorization": "Bearer " + key, **(provider_headers or {})}
    # There is deliberately no redirect following or automatic POST retry.
    # A timeout after dispatch does not establish that nothing was committed.
    try:
        with httpx.Client(timeout=httpx.Timeout(2.3 if kind == "slack" else 12, connect=2),
                          follow_redirects=False, trust_env=False) as client:
            with client.stream("GET" if kind == "health" else "POST", url + ROUTES[kind],
                               content=body, headers=headers) as response:
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_RESPONSE:
                        raise ValueError("Oversized response")
                    chunks.append(chunk)
                if not 200 <= response.status_code < 600 or 300 <= response.status_code < 400:
                    raise ValueError("Invalid response")
                reply(handler, response.status_code, b"".join(chunks),
                      response.headers.get("Content-Type", "application/octet-stream"))
    except (httpx.HTTPError, ValueError):
        reply(handler, 502, b"gateway response unavailable; outcome may be unknown")


def maybe_relay(handler, kind):
    # Set only by the in-process origin adapter, never by request headers.
    if getattr(handler, "_gateway_origin", False) is True:
        return False
    mode = os.environ.get("OUTREACH_GATEWAY_MODE", "")
    if mode == "legacy" or (not mode and not any(os.environ.get(key) for key in ("OUTREACH_GATEWAY_URL", *KEYS.values()))):
        return False
    if mode != "relay":
        reply(handler, 503)
        return True
    try:
        if handler.headers.get("Transfer-Encoding"):
            raise ValueError("Unsupported framing")
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length <= (65536 if kind == "rb2b" else MAX_BODY):
            raise ValueError("Invalid size")
        body = handler.rfile.read(length)
        if len(body) != length:
            raise ValueError("Truncated body")
    except ValueError:
        reply(handler, 400, b"invalid request body")
        return True
    if kind == "slack":
        from api.slack_enrich import verify_signature
        timestamp = handler.headers.get("X-Slack-Request-Timestamp", "")
        signature = handler.headers.get("X-Slack-Signature", "")
        try:
            valid = verify_signature(body.decode("utf-8"), timestamp, signature,
                                     secret=os.environ.get("SLACK_SIGNING_SECRET", ""))
        except UnicodeError:
            valid = False
        if not valid:
            reply(handler, 401, b"invalid signature")
            return True
        headers = {"X-Slack-Request-Timestamp": timestamp, "X-Slack-Signature": signature,
                   "Content-Type": "application/x-www-form-urlencoded"}
    else:
        from api.rb2b_webhook import authorized
        secret = os.environ.get("RB2B_WEBHOOK_TOKEN", "")
        if not authorized(handler.path, secret):
            reply(handler, 401, b"unauthorized")
            return True
        headers = {"X-RB2B-Webhook-Token": secret,
                   "Content-Type": handler.headers.get("Content-Type", "")}
    forward(handler, kind, body, headers)
    return True
