"""Turn a raw Gmail delivery-failure notice into a structured bounce. Pure Python."""

import email
import email.errors
import email.policy
import re
from dataclasses import dataclass

MAX_TEXT = 300
MAX_NOTICE_BYTES = 1_048_576
MAX_ADDRESS_FIELD = 320
MAX_MESSAGE_ID = 998
MAX_STATUS_CODE = 16
MAX_BODY_SCAN = 20_000
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_CODE_RE = re.compile(r"\b[245]\.\d{1,3}\.\d{1,3}\b")
_ADDR_RE = re.compile(r"[^\s<>;,\"'@]{1,64}@[^\s<>;,\"'@]{1,255}")
_PARSE_ERRORS = (email.errors.MessageError, LookupError, UnicodeError, ValueError, RecursionError)


@dataclass(frozen=True)
class ParsedBounce:
    recipient: str
    kind: str
    status_code: str
    reason: str
    diagnostic: str
    original_message_id: str
    original_subject: str


def classify(action: str, status: str, diagnostic: str) -> tuple[str, str]:
    action = (action or "").strip().lower()
    status = (status or "").strip()
    text = (diagnostic or "").lower()
    kind = "hard" if action == "failed" or status.startswith("5") else "soft"
    if status in {"5.4.14", "5.4.6"} or "hop count" in text or "mail loop" in text:
        return kind, "mail_loop"
    if status in {"5.1.1", "5.1.2", "5.1.3", "5.1.6", "5.1.10"}:
        return kind, "no_such_mailbox"
    if re.fullmatch(r"\d\.2\.2", status):
        return kind, "mailbox_full"
    if status == "5.4.1" or status.startswith("5.7."):
        return kind, "policy_block"
    if status.startswith(("4.4.", "4.7.")) or status == "5.4.4":
        return kind, "unreachable"
    return kind, "other"


def _text(value: str, limit: int) -> str:
    """One line of printable text: whitespace runs become one space, control characters go."""
    return _CONTROL_RE.sub("", " ".join(str(value or "").split()))[:limit]


def _status_code(*sources: str) -> str:
    """The first bounded x.y.z code found, so `5.0.0 (permanent failure)` gives `5.0.0`."""
    for source in sources:
        match = _CODE_RE.search((source or "")[:MAX_BODY_SCAN])
        if match:
            return match.group(0)[:MAX_STATUS_CODE]
    return ""


def _address(value: str) -> str:
    match = _ADDR_RE.search((value or "")[:MAX_ADDRESS_FIELD].split(";", 1)[-1])
    return _text(match.group(0).lower(), MAX_ADDRESS_FIELD) if match else ""


def _clean_id(value: str) -> str:
    return _text(value, MAX_MESSAGE_ID * 2).strip("<> ")[:MAX_MESSAGE_ID]


def _status_blocks(msg) -> list:
    for part in msg.walk():
        if part.get_content_type() == "message/delivery-status":
            payload = part.get_payload()
            return [p for p in payload if hasattr(p, "get")] if isinstance(payload, list) else []
    return []


def _original(msg) -> tuple[str, str]:
    for part in msg.walk():
        if part.get_content_type() in ("message/rfc822", "text/rfc822-headers"):
            payload = part.get_payload()
            inner = payload[0] if isinstance(payload, list) and payload else None
            if inner is None:
                inner = email.message_from_string(str(payload or ""), policy=email.policy.default)
            return (
                _clean_id(str(inner.get("Message-ID", ""))),
                _text(inner.get("Subject", ""), MAX_TEXT),
            )
    return "", ""


def _body_text(msg) -> str:
    for part in msg.walk():
        if part.get_content_type() == "text/plain":
            return part.get_content()
    return ""


def parse_bounce(raw: bytes) -> ParsedBounce | None:
    if not raw:
        return None
    try:
        # the status part and the original's headers come before any large attachment
        msg = email.message_from_bytes(raw[:MAX_NOTICE_BYTES], policy=email.policy.default)
        recipient = action = status = diagnostic = ""
        for block in _status_blocks(msg):
            candidate = _address(str(block.get("Final-Recipient") or block.get("Original-Recipient") or ""))
            if not candidate:
                continue
            block_action = str(block.get("Action", "")).strip().lower()
            if block_action not in ("failed", "delayed", ""):
                continue
            recipient, action = candidate, block_action
            diagnostic = _text(str(block.get("Diagnostic-Code", ""))[:MAX_BODY_SCAN], MAX_BODY_SCAN)
            status = _status_code(str(block.get("Status", "")), diagnostic)
            break
        if not recipient:
            recipient = _address("x;" + str(msg.get("X-Failed-Recipients", "")).split(",")[0])
            if not recipient:
                return None
            # a mail server that names the failed address in this header reports a failure
            action = "failed"
            body = _body_text(msg)
            status = _status_code(body)
            diagnostic = _text(body[:MAX_TEXT * 2], MAX_TEXT * 2)
        message_id, subject = _original(msg)
    except _PARSE_ERRORS:
        return None
    kind, reason = classify(action, status, diagnostic)
    return ParsedBounce(
        recipient=recipient,
        kind=kind,
        status_code=status,
        reason=reason,
        diagnostic=diagnostic[:MAX_TEXT],
        original_message_id=message_id,
        original_subject=subject,
    )
