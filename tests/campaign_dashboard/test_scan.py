from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from campaign_dashboard import config, scan, store
from campaign_dashboard.gmail_api import GmailAuthError, RawMessage
from email_bounces.models import BounceNotice, BounceScan
from tests.campaign_dashboard import builders as b

FIX = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)
SENT = T0 - timedelta(days=3)


def ms(moment):
    return int(moment.timestamp() * 1000)


def msg(message_id, fixture, when):
    return RawMessage(message_id, "t-" + message_id, ms(when), (FIX / fixture).read_bytes())


class FakeGmail:
    def __init__(self, email="ariant@boundera.io", messages=None, fail=None):
        self.email = email
        self.messages = messages or {}
        self.fail = fail
        self.fetched = []

    def profile_email(self):
        if self.fail:
            raise self.fail
        return self.email

    def list_message_ids(self, query):
        return list(self.messages)

    def get_raw(self, message_id):
        self.fetched.append(message_id)
        return self.messages[message_id]


def three_messages():
    return {
        # received after the send: matched by the original Message-ID
        "m1": msg("m1", "hard_no_mailbox.eml", T0 - timedelta(days=1)),
        # a recipient no Lead has: stored, stays unlinked
        "m2": msg("m2", "two_recipients.eml", T0 - timedelta(days=1)),
        "m3": msg("m3", "not_a_bounce.eml", T0),
    }


def run(pg, gmail, *, now=T0, trigger="schedule"):
    return scan.run_scan(
        pg, mailbox="arian_boundera", trigger=trigger, gmail=gmail, now=now, commit=lambda: None
    )


def test_scan_stores_new_notices_skips_non_bounces_and_matches(pg):
    deal = b.person(b.campaign("C1"), email="pat.lee@example.com")
    b.gmail_send(deal, sent_at=SENT, rfc_id="<CAExample123@mail.gmail.com>")
    result = run(pg, FakeGmail(messages=three_messages()))
    assert result == scan.ScanResult(
        "arian_boundera", "ok", listed=3, fetched=3, stored=2, matched=1, skipped=1
    )
    row = BounceScan.objects.get()
    assert row.finished_at is not None and row.error == ""
    assert BounceNotice.objects.filter(campaign__isnull=False).count() == 1


def test_second_scan_fetches_only_the_non_bounce_and_adds_no_rows(pg):
    gmail = FakeGmail(messages=three_messages())
    run(pg, gmail)
    gmail.fetched.clear()
    result = run(pg, gmail, now=T0 + timedelta(hours=1))
    assert (result.status, result.listed, result.fetched, result.stored, result.skipped) == (
        "ok", 3, 1, 0, 1,
    )
    assert gmail.fetched == ["m3"]
    assert BounceNotice.objects.count() == 2


def test_wrong_mailbox_token_is_an_error_and_fetches_nothing(pg):
    gmail = FakeGmail(email="someone@else.com", messages=three_messages())
    result = run(pg, gmail)
    assert (result.status, result.error) == ("error", "WrongMailbox")
    assert gmail.fetched == []
    assert BounceScan.objects.get().error == "WrongMailbox"


def test_rejected_token_is_recorded_and_does_not_raise(pg):
    result = run(pg, FakeGmail(fail=GmailAuthError()))
    assert (result.status, result.error) == ("error", "GmailAuthError")
    row = BounceScan.objects.get()
    assert row.finished_at is not None and row.error == "GmailAuthError"


def test_cap_marks_the_scan_capped_so_the_window_does_not_advance(pg, monkeypatch):
    monkeypatch.setattr(config, "MAX_NEW_MESSAGES_PER_SCAN", 1)
    result = run(pg, FakeGmail(messages=three_messages()))
    assert (result.status, result.stored, result.fetched, result.error) == ("capped", 1, 1, "capped")
    assert store.scan_window_start(pg, "arian_boundera") == date(2026, 9, 1)


def test_unexpected_error_closes_the_scan_row_then_propagates(pg):
    with pytest.raises(RuntimeError):
        run(pg, FakeGmail(fail=RuntimeError("boom")))
    row = BounceScan.objects.get()
    assert row.error == "RuntimeError" and row.finished_at is not None


def test_refused_scans_report_running_and_cooldown(pg):
    store.begin_scan(pg, "arian_boundera", "schedule", T0)  # left unfinished
    assert run(pg, FakeGmail(), now=T0 + timedelta(seconds=5), trigger="button").status == "running"
    BounceScan.objects.all().update(finished_at=T0 + timedelta(seconds=10))
    assert run(pg, FakeGmail(), now=T0 + timedelta(seconds=20), trigger="button").status == "cooldown"


class FakeConn:
    def __init__(self):
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def commit(self):
        pass


class FakeHttp:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def test_scan_all_reports_unconfigured_mailboxes_and_isolates_failures(monkeypatch):
    calls, conns, https = [], [], []

    def fake_run_scan(conn, *, mailbox, **kw):
        calls.append(mailbox)
        return scan.ScanResult(mailbox, "error", error="GmailAuthError")

    def connect():
        conns.append(FakeConn())
        return conns[-1]

    def http_factory():
        https.append(FakeHttp())
        return https[-1]

    monkeypatch.setattr(scan, "run_scan", fake_run_scan)
    env = {
        "GMAIL_READONLY_CLIENT_ID": "cid",
        "GMAIL_READONLY_CLIENT_SECRET": "cs",
        config.MAILBOXES["arian_boundera"].token_env: "rt",
    }
    results = scan.scan_all(connect, trigger="schedule", env=env, now=T0, http_factory=http_factory)
    assert [(r.mailbox, r.status) for r in results] == [
        ("arian_boundera", "error"),
        ("eddy_boundera", "not_configured"),
    ]
    assert calls == ["arian_boundera"]
    assert len(conns) == 1 and conns[0].closed  # never connected for the unconfigured mailbox
    assert len(https) == 1 and https[0].closed

    # a full environment returns both results; Arian's failure does not stop Eddy's
    env[config.MAILBOXES["eddy_boundera"].token_env] = "rt2"
    results = scan.scan_all(connect, trigger="schedule", env=env, now=T0, http_factory=http_factory)
    assert [r.mailbox for r in results] == ["arian_boundera", "eddy_boundera"]
    assert all(c.closed for c in conns) and all(h.closed for h in https)
