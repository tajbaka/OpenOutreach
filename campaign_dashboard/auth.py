"""Password, session cookie and cron-secret checks. Standard library only."""

import hashlib
import hmac

COOKIE_NAME = "oo_dash"
COOKIE_MAX_AGE = 7 * 24 * 3600
MIN_PASSWORD_LENGTH = 16
MIN_COOKIE_SECRET_LENGTH = 32
_MIN_CRON_SECRET_LENGTH = 16


def _equal(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def password_ok(submitted: str, expected: str) -> bool:
    if len(expected) < MIN_PASSWORD_LENGTH:
        return False
    return _equal(submitted, expected)


def _sign(expiry: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), expiry.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_cookie(secret: str, now: int) -> str:
    expiry = str(now + COOKIE_MAX_AGE)
    return f"{expiry}.{_sign(expiry, secret)}"


def cookie_valid(value: str, secret: str, now: int) -> bool:
    parts = value.split(".")
    if len(parts) != 2:
        return False
    expiry, signature = parts
    if not expiry.isascii() or not expiry.isdigit():
        return False
    if not _equal(signature, _sign(expiry, secret)):
        return False
    return int(expiry) >= now


def cron_authorized(header: str, secret: str) -> bool:
    if len(secret) < _MIN_CRON_SECRET_LENGTH:
        return False
    return _equal(header, f"Bearer {secret}")
