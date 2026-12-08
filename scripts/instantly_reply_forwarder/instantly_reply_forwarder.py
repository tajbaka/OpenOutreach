"""Dedicated Windows notification runner. See README.md before installation.

Instantly: GET only. Gmail: fixed-recipient notification drafts and sends only.
No campaign worker, database, mailbox forwarding, or prospect-send mutations.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, getaddresses, parseaddr
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import platform
import re
import socket
import sqlite3
import sys
import time
from uuid import UUID

CAMPAIGN = "ee12bb99-6aca-4135-9e40-1842c6c70fa5"
ORGANIZATION = "01d9eb41-e761-4a6e-8c18-bef65716a6d8"
DESTINATION = "ariant@boundera.io"
SENDERS = frozenset({
    "arian.taj@meetboundera.com", "arian@meetboundera.com",
    "arian@tryboundera.com", "arian.taj@tryboundera.com",
    "arian.taj@teamboundera.com", "arian@teamboundera.com",
})
TEST_ID = "00000000-0000-4000-8000-000000000001"
UNIBOX = "https://app.instantly.ai/app/unibox"
STATE_RELATIVE = Path("local_notes/instantly-reply-forwarder")


class Hold(Exception):
    """Retryable read/classification issue; no send has been attempted."""


class Stop(Exception):
    """Configuration, identity or safety failure."""


class RateLimited(Exception):
    def __init__(self, seconds):
        self.seconds = seconds


def now():
    return datetime.now(timezone.utc)


def stamp(value=None):
    return (value or now()).isoformat(timespec="microseconds").replace("+00:00", "Z")


def date(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        raise Hold("missing_or_invalid_timestamp") from None


def uuid(value):
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError):
        raise Stop("invalid_provider_id") from None


def validated_thread_id(value):
    # Instantly thread IDs are opaque; current IDs include non-UUID values.
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", value):
        raise Hold("missing_or_invalid_thread_id")
    return value


def clean(value, limit=500):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()[:limit]


def addresses(value):
    if not isinstance(value, str):
        return set()
    return {addr.lower() for _, addr in getaddresses([value]) if addr}


def sender_address(email):
    raw = email.get("from_address_email")
    if not isinstance(raw, str) or "\r" in raw or "\n" in raw:
        raise Hold("missing_or_invalid_sender")
    addr = parseaddr(raw)[1].lower()
    if not re.fullmatch(r"[^\s<>@,]+@[^\s<>@,]+\.[^\s<>@,]+", addr):
        raise Hold("missing_or_invalid_sender")
    return addr


class PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head"}:
            self.hidden += 1
        elif not self.hidden and tag in {"br", "p", "div", "li", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def body_text(email):
    if email.get("body_fallback_reason"):
        raise Hold("full_body_unavailable")
    body = email.get("body") or {}
    text = body.get("text")
    if not text and body.get("html"):
        parser = PlainHTML()
        parser.feed(body["html"])
        text = "".join(parser.parts)
    if not text and not (email.get("attachment_json") or {}).get("files"):
        raise Hold("empty_body")
    if len(str(text or "").encode("utf-8")) > 5_000_000:
        raise Hold("body_exceeds_notification_limit")
    return str(text or "(No text body; see attachments in the original mailbox.)")


def classify(email, baseline, active_senders):
    """Return a permanent skip reason or None. Uncertain evidence is held."""
    uuid(email.get("id"))
    if email.get("campaign_id") != CAMPAIGN or email.get("organization_id") != ORGANIZATION:
        return "outside_campaign"
    if email.get("ue_type") != 2:
        return "not_received"
    account = str(email.get("eaccount") or "").lower()
    if account not in SENDERS or account not in active_senders:
        raise Hold("sender_account_not_in_verified_campaign")
    if date(email.get("timestamp_created")) < baseline or date(email.get("timestamp_email")) < baseline:
        return "before_activation"
    if email.get("is_auto_reply") == 1:
        return "provider_auto_reply"
    if email.get("is_auto_reply") != 0:
        raise Hold("auto_reply_classification_missing")
    sender = sender_address(email)
    if sender in SENDERS or sender == DESTINATION:
        return "own_sender"
    if re.match(r"^(mailer-daemon|postmaster|no-?reply|do-?not-?reply)([+._-]|@)", sender, re.I):
        return "automated_sender"
    subject = re.sub(r"^(?:(?:re|fw|fwd):\s*)+", "", str(email.get("subject") or ""), flags=re.I)
    if re.match(r"^(automatic reply|auto(?:matic)?[- ]response|out of (?:the )?office|undeliver(?:ed|able)|delivery (?:status|failure)|mail delivery (?:failed|subsystem)|returned mail)\b", subject, re.I):
        return "automated_subject"
    if not email.get("thread_id") or not email.get("lead"):
        raise Hold("missing_campaign_thread_or_lead")
    validated_thread_id(email["thread_id"])
    body_text(email)
    return None


def matches_prior_outreach(reply, sent):
    return (
        sent.get("ue_type") == 1
        and sent.get("campaign_id") == CAMPAIGN
        and sent.get("organization_id") == ORGANIZATION
        and sent.get("thread_id") == reply.get("thread_id")
        and str(sent.get("eaccount") or "").lower() == str(reply.get("eaccount") or "").lower()
        and str(reply.get("lead") or "").lower() in addresses(sent.get("to_address_email_list"))
        and date(sent.get("timestamp_email")) <= date(reply.get("timestamp_email"))
    )


class Instantly:
    def __init__(self, key):
        import requests
        self.session = requests.Session()
        self.session.headers["Authorization"] = "Bearer " + key
        self.last_request = 0.0

    def get(self, path, params=None):
        # Deliberately no write method and no automatic HTTP retries.
        time.sleep(max(0.0, 3.2 - (time.monotonic() - self.last_request)))
        self.last_request = time.monotonic()
        response = self.session.get("https://api.instantly.ai/api/v2/" + path,
                                    params=params, timeout=(10, 30), allow_redirects=False)
        if response.status_code == 429:
            retry = response.headers.get("Retry-After", "60")
            raise RateLimited(max(60, int(retry) if retry.isdigit() else 60))
        if response.status_code != 200:
            raise Stop("instantly_http_" + str(response.status_code))
        return response.json()

    def campaign(self):
        item = self.get("campaigns/" + CAMPAIGN)
        if item.get("id") != CAMPAIGN or item.get("organization") != ORGANIZATION:
            raise Stop("campaign_or_workspace_identity_mismatch")
        senders = {str(x).lower() for x in item.get("email_list", [])}
        if not senders.intersection(SENDERS):
            raise Stop("no_expected_senders_in_campaign")
        return item, senders

    def pages(self, **params):
        cursors = set()
        for _ in range(1000):
            data = self.get("emails", {"limit": 100, "mode": "emode_all", "sort_order": "asc",
                                     "latest_of_thread": "false", **params})
            if not isinstance(data.get("items"), list):
                raise Stop("invalid_email_page")
            yield data["items"]
            cursor = data.get("next_starting_after")
            if not cursor:
                return
            if cursor in cursors:
                raise Stop("repeated_pagination_cursor")
            cursors.add(cursor)
            params["starting_after"] = cursor
        raise Stop("pagination_limit_exceeded")

    def full_email(self, email_id):
        item = self.get("emails/" + uuid(email_id))
        if item.get("id") != email_id:
            raise Stop("email_identity_mismatch")
        return item

    def verify_thread(self, reply):
        for page in self.pages(campaign_id=CAMPAIGN, email_type="sent", preview_only="true",
                               search="thread:" + validated_thread_id(reply["thread_id"])):
            for sent in page:
                if matches_prior_outreach(reply, sent):
                    return
        raise Hold("no_matching_prior_campaign_send")


def notification(email):
    sender = sender_address(email)
    name = sender
    for item in email.get("from_address_json") or []:
        if isinstance(item, dict) and str(item.get("address") or "").lower() == sender and item.get("name"):
            name = clean(item["name"], 100)
            break
    msg = EmailMessage()
    msg["From"] = "Instantly replies <" + DESTINATION + ">"
    msg["To"] = DESTINATION
    msg["Subject"] = "[Instantly reply] " + name + " — " + clean(email.get("subject") or "(no subject)", 180)
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = "<instantly-reply-" + uuid(email["id"]) + "@boundera.io>"
    # Never set a prospect Reply-To; this is an internal notification, not a new outbound thread.
    attachments = (email.get("attachment_json") or {}).get("files") or []
    attachment_note = ""
    if attachments:
        attachment_note = "\nAttachments remain in the original mailbox: " + ", ".join(clean(x.get("filename"), 150) for x in attachments) + "\n"
    msg.set_content(
        "Campaign reply copied from Instantly. To respond, use the original sending mailbox; "
        "replying to this notification sends to yourself.\n"
        "Open Instantly: " + UNIBOX + "\n\n"
        "From: " + clean(sender) + "\n"
        "Original mailbox: " + clean(email.get("eaccount")) + "\n"
        "Date: " + clean(email.get("timestamp_email")) + "\n"
        "Original subject: " + clean(email.get("subject")) + "\n"
        "Campaign: " + CAMPAIGN + "\n"
        "Instantly message ID: " + uuid(email["id"]) + "\n"
        + attachment_note + "\n--- Original reply ---\n\n" + body_text(email)
    )
    return msg


def fingerprint(msg):
    if msg.is_multipart() or msg.get_content_type() != "text/plain":
        raise Stop("unexpected_notification_mime")
    required = {}
    for header in ("From", "To", "Subject", "Message-ID"):
        values = msg.get_all(header, [])
        if len(values) != 1:
            raise Stop("unexpected_notification_headers")
        required[header] = str(values[0])
    if addresses(required["To"]) != {DESTINATION} or parseaddr(required["From"])[1] != DESTINATION:
        raise Stop("notification_recipient_or_sender_changed")
    if any(msg.get_all(h) for h in ("Cc", "Bcc", "Reply-To", "Resent-To", "Resent-Cc", "Resent-Bcc")):
        raise Stop("unexpected_notification_recipients")
    required["body"] = msg.get_content().replace("\r\n", "\n")
    return hashlib.sha256(json.dumps(required, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Gmail:
    def __init__(self):
        # Reuse the repository's OAuth flow. This import does not start a worker.
        from gmail.client import GmailClient
        client = GmailClient(operator="Arian")
        self.service = client._service
        self.service._http.timeout = 45
        profile = self.service.users().getProfile(userId="me").execute(num_retries=0)
        if str(profile.get("emailAddress", "")).lower() != DESTINATION:
            raise Stop("gmail_authenticated_mailbox_mismatch")
        alias = client.send_as_aliases().get(DESTINATION, {})
        if not alias or not (alias.get("isPrimary") or alias.get("verificationStatus") == "accepted"):
            raise Stop("gmail_sender_identity_not_verified")

    def create_draft(self, msg):
        raw = base64.urlsafe_b64encode(msg.as_bytes(policy=policy.SMTP)).decode()
        return self.service.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute(num_retries=0)["id"]

    def check_draft(self, draft_id, expected):
        data = self.service.users().drafts().get(userId="me", id=draft_id, format="raw").execute(num_retries=0)
        if data.get("id") != draft_id:
            raise Stop("gmail_draft_identity_changed")
        msg = parse_raw(data["message"]["raw"])
        if fingerprint(msg) != fingerprint(expected):
            raise Stop("gmail_draft_content_changed")

    def send_draft(self, draft_id):
        return self.service.users().drafts().send(userId="me", body={"id": draft_id}).execute(num_retries=0)

    def check_sent(self, sent, expected):
        data = self.service.users().messages().get(userId="me", id=sent["id"], format="raw").execute(num_retries=0)
        if data.get("id") != sent["id"] or data.get("threadId") != sent.get("threadId") or "SENT" not in data.get("labelIds", []):
            raise Stop("gmail_sent_identity_or_label_mismatch")
        if fingerprint(parse_raw(data["raw"])) != fingerprint(expected):
            raise Stop("gmail_sent_content_mismatch")
        return data.get("labelIds", [])


def parse_raw(raw):
    return BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


class Ledger:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / "state.sqlite3", timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY, state TEXT NOT NULL, next_try TEXT NOT NULL,
            reason TEXT, draft_id TEXT, gmail_id TEXT, gmail_thread_id TEXT,
            mime_sha256 TEXT, rfc_message_id TEXT, updated TEXT NOT NULL);
        """)

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set(self, key, value):
        with self.db:
            self.db.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def enqueue(self, email_id):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO messages (id,state,next_try,updated) VALUES (?, 'pending', ?, ?)", (uuid(email_id), stamp(), stamp()))

    def row(self, email_id):
        return self.db.execute("SELECT * FROM messages WHERE id=?", (email_id,)).fetchone()

    def mark(self, email_id, state, **values):
        if not set(values) <= {"reason", "draft_id", "gmail_id", "gmail_thread_id", "mime_sha256", "rfc_message_id", "next_try"}:
            raise Stop("invalid_ledger_update")
        values.update(state=state, updated=stamp())
        with self.db:
            self.db.execute("UPDATE messages SET " + ",".join(k + "=?" for k in values) + " WHERE id=?", (*values.values(), email_id))

    def summary(self):
        return {r[0]: r[1] for r in self.db.execute("SELECT state,COUNT(*) FROM messages GROUP BY state")}


@contextmanager
def process_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    handle = (directory / "runner.lock").open("a+b")
    handle.seek(0)
    handle.write(b"0")
    handle.flush()
    handle.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise Stop("another_forwarder_is_running") from None
    try:
        yield
    finally:
        handle.close()  # OS releases the lock even if the process is killed.


def deliver(ledger, email_id, msg, gmail):
    """At most one submission attempt, durably recorded before any mutation."""
    if ledger.row(email_id)["state"] != "pending":
        return False
    digest = fingerprint(msg)
    ledger.mark(email_id, "preparing", mime_sha256=digest, rfc_message_id=str(msg["Message-ID"]))
    try:
        draft_id = gmail.create_draft(msg)
        ledger.mark(email_id, "draft_ready", draft_id=draft_id)
        gmail.check_draft(draft_id, msg)
        # A crash at/after this write is an uncertain send, never an automatic retry.
        ledger.mark(email_id, "sending")
        sent = gmail.send_draft(draft_id)
        ledger.mark(email_id, "sent_unverified", gmail_id=sent.get("id"), gmail_thread_id=sent.get("threadId"))
        labels = gmail.check_sent(sent, msg)
        ledger.mark(email_id, "sent", reason="sent_verified;inbox=" + str("INBOX" in labels).lower())
        return True
    except Exception as exc:
        state = ledger.row(email_id)["state"]
        ledger.mark(email_id, "uncertain" if state in {"sending", "sent_unverified"} else "draft_hold",
                    reason=type(exc).__name__)
        raise Stop("gmail_notification_held_" + email_id) from None


def discover(api, ledger, baseline):
    cutoff = now() - timedelta(seconds=5)
    last = date(ledger.get("watermark", stamp(baseline)))
    start = max(baseline, last - timedelta(minutes=15))
    # Daily one-day overlap catches delayed indexing; IDs make rescans harmless.
    daily = ledger.get("last_daily_scan")
    if not daily or now() - date(daily) >= timedelta(days=1):
        start = max(baseline, min(start, cutoff - timedelta(days=1)))
        daily_scan = True
    else:
        daily_scan = False
    if cutoff <= start:
        return
    for page in api.pages(campaign_id=CAMPAIGN, email_type="received", preview_only="true",
                           min_timestamp_created=stamp(start), max_timestamp_created=stamp(cutoff)):
        for item in page:
            ledger.enqueue(item["id"])
    # Never advance after a partial/failed paginated read.
    ledger.set("watermark", stamp(cutoff))
    if daily_scan:
        ledger.set("last_daily_scan", stamp(cutoff))


def run_once(api, ledger, active_senders, gmail_factory=Gmail):
    baseline = date(ledger.get("baseline"))
    discover(api, ledger, baseline)
    gmail = None
    rows = ledger.db.execute("SELECT id FROM messages WHERE state='pending' AND next_try<=? ORDER BY next_try,id LIMIT 20", (stamp(),)).fetchall()
    for row in rows:
        email_id = row[0]
        try:
            reply = api.full_email(email_id)
            reason = classify(reply, baseline, active_senders)
            if reason:
                ledger.mark(email_id, "skipped", reason=reason)
                continue
            api.verify_thread(reply)
            msg = notification(reply)
            if gmail is None:
                gmail = gmail_factory()
            deliver(ledger, email_id, msg, gmail)
        except Hold as exc:
            ledger.mark(email_id, "pending", reason=str(exc), next_try=stamp(now() + timedelta(minutes=10)))
    ledger.set("last_success", stamp())


def preflight(api):
    campaign, senders = api.campaign()
    response = api.get("emails", {"campaign_id": CAMPAIGN, "limit": 1, "email_type": "received"})
    if not isinstance(response.get("items"), list):
        raise Stop("invalid_email_page")
    Gmail()
    return {"ok": True, "campaign_id": CAMPAIGN, "campaign_name": campaign.get("name"),
            "campaign_status": campaign.get("status"), "mailbox": DESTINATION,
            "expected_sender_count": len(senders.intersection(SENDERS)), "messages_sent": 0}


def test_message():
    msg = EmailMessage()
    msg["From"] = "Instantly replies <" + DESTINATION + ">"
    msg["To"] = DESTINATION
    msg["Subject"] = "[Instantly reply] Setup test — Windows notification runner"
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = "<instantly-reply-" + TEST_ID + "@boundera.io>"
    msg.set_content("Setup test only. This is not a prospect reply.\n\nThe Windows runner can send reply notifications to this mailbox. This verifies Gmail submission, not Instantly's detection of a real prospect reply.\n")
    return msg


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["preflight", "initialize", "preview", "run", "test-send", "status"])
    parser.add_argument("--repo", required=True, type=Path)
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    if not (repo / "gmail/client.py").is_file() or not (repo / "gmail/auth.py").is_file():
        raise Stop("not_an_openoutreach_checkout")
    if args.command in {"initialize", "run", "test-send"} and os.name != "nt":
        raise Stop("activation_and_sends_are_windows_only")
    os.chdir(repo)
    sys.path.insert(0, str(repo))
    socket.setdefaulttimeout(45)
    from dotenv import dotenv_values
    key = os.environ.get("INSTANTLY_API_KEY") or dotenv_values(repo / ".env").get("INSTANTLY_API_KEY")
    if args.command == "preflight":
        if not key:
            raise Stop("missing_INSTANTLY_API_KEY_in_windows_env")
        print(json.dumps(preflight(Instantly(key)), ensure_ascii=False))
        return 0
    directory = repo / STATE_RELATIVE
    with process_lock(directory):
        ledger = Ledger(directory)
        scope = json.dumps({"campaign": CAMPAIGN, "organization": ORGANIZATION, "to": DESTINATION, "senders": sorted(SENDERS)}, sort_keys=True)
        if ledger.get("scope") and ledger.get("scope") != scope:
            raise Stop("state_scope_changed_do_not_reset_ledger")
        if ledger.get("host") and ledger.get("host") != platform.node():
            raise Stop("state_belongs_to_another_computer")
        if ledger.get("baseline") and (ledger.get("scope") != scope or ledger.get("host") != platform.node()):
            raise Stop("incomplete_state_identity_do_not_reset_ledger")
        if args.command == "status":
            setup = ledger.row(TEST_ID)
            print(json.dumps({"baseline": ledger.get("baseline"), "last_success": ledger.get("last_success"),
                              "last_error": ledger.get("last_error"), "messages": ledger.summary(),
                              "setup_test": dict(setup) if setup else None,
                              "holds": [dict(r) for r in ledger.db.execute("SELECT id,state,reason,draft_id,gmail_id,rfc_message_id FROM messages WHERE state NOT IN ('sent','skipped') ORDER BY updated LIMIT 100")]}, ensure_ascii=False))
            return 0 if ledger.get("baseline") else 2
        if not key:
            raise Stop("missing_INSTANTLY_API_KEY_in_windows_env")
        api = Instantly(key)
        if args.command == "initialize":
            if ledger.get("baseline"):
                raise Stop("already_initialized_baseline_was_not_reset")
            receipt = preflight(api)
            ledger.set("scope", scope)
            ledger.set("host", platform.node())
            ledger.set("baseline", stamp())
            ledger.set("watermark", ledger.get("baseline"))
            print(json.dumps({**receipt, "baseline": ledger.get("baseline")}))
            return 0
        if not ledger.get("baseline"):
            raise Stop("not_initialized_run_preflight_then_initialize_on_windows")
        try:
            if args.command == "test-send":
                ledger.enqueue(TEST_ID)
                sent = deliver(ledger, TEST_ID, test_message(), Gmail())
                print(json.dumps({"test_sent_this_run": sent, "receipt": dict(ledger.row(TEST_ID))}))
                return 0 if ledger.row(TEST_ID)["state"] == "sent" else 2
            retry_after = ledger.get("retry_after")
            if retry_after and now() < date(retry_after):
                raise Stop("api_cooldown_until_" + retry_after)
            _, senders = api.campaign()
            if args.command == "preview":
                # Read only, with no cursor/queue changes, Gmail writes or broad history dump.
                counts = {"eligible": 0, "skipped": 0, "held": 0}
                for page in api.pages(campaign_id=CAMPAIGN, email_type="received", preview_only="true",
                                      min_timestamp_created=ledger.get("baseline"), max_timestamp_created=stamp()):
                    for item in page:
                        try:
                            reply = api.full_email(item["id"])
                            if classify(reply, date(ledger.get("baseline")), senders):
                                counts["skipped"] += 1
                            else:
                                api.verify_thread(reply)
                                counts["eligible"] += 1
                        except Hold:
                            counts["held"] += 1
                print(json.dumps({"preview": counts, "messages_sent": 0}))
            else:
                run_once(api, ledger, senders)
                ledger.set("last_error", "")
                print(json.dumps({"ok": True, "at": stamp(), "messages": ledger.summary()}))
                # Nonzero makes held submissions visible in Task Scheduler, without retrying them.
                if any(k in ledger.summary() for k in ("preparing", "draft_ready", "sending", "sent_unverified", "uncertain", "draft_hold")):
                    return 2
            return 0
        except RateLimited as exc:
            ledger.set("retry_after", stamp(now() + timedelta(seconds=exc.seconds)))
            ledger.set("last_error", "instantly_rate_limited")
            raise Stop("instantly_rate_limited") from None
        except Exception as exc:
            ledger.set("last_error", (str(exc) if isinstance(exc, Stop) else type(exc).__name__)[:200])
            raise


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # Provider exceptions can contain message bodies, URLs or credentials. Never log them.
        print(json.dumps({"ok": False, "error": str(exc) if isinstance(exc, Stop) else type(exc).__name__}))
        sys.exit(1)
