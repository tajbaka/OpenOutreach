from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from campaign_dashboard import store
from campaign_dashboard.bounce_parser import ParsedBounce, parse_bounce
from email_bounces.models import BounceNotice, BounceScan
from tests.campaign_dashboard import builders as b

T0 = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)
FIXTURES = Path(__file__).parent / "fixtures"


def parsed(recipient="pat@example.com", msgid="", kind="hard"):
    return ParsedBounce(recipient, kind, "5.1.1", "no_such_mailbox", "smtp; 550", msgid, "Subject")


def test_scan_lock_cooldown_and_stale_recovery(pg):
    first, why = store.begin_scan(pg, "arian_boundera", "button", T0)
    assert first and why == ""
    assert store.begin_scan(pg, "arian_boundera", "button", T0 + timedelta(seconds=5)) == (None, "running")
    assert store.begin_scan(pg, "eddy_boundera", "button", T0)[0]  # other mailbox is independent
    store.finish_scan(pg, first, now=T0 + timedelta(seconds=30), listed=3, fetched=3, stored=2, matched=1, skipped=1)
    assert store.begin_scan(pg, "arian_boundera", "button", T0 + timedelta(seconds=100)) == (None, "cooldown")
    assert store.begin_scan(pg, "arian_boundera", "schedule", T0 + timedelta(seconds=100))[0]  # schedule ignores cooldown
    # an unfinished scan older than SCAN_STALE_SECONDS is closed as abandoned and no longer blocks
    later = T0 + timedelta(seconds=100 + 601)
    assert store.begin_scan(pg, "arian_boundera", "button", later)[0]
    assert BounceScan.objects.filter(error="abandoned").count() == 1


def test_window_starts_at_backfill_then_two_days_before_last_clean_scan(pg):
    assert store.scan_window_start(pg, "arian_boundera") == date(2026, 9, 1)
    sid, _ = store.begin_scan(pg, "arian_boundera", "schedule", T0)
    store.finish_scan(pg, sid, now=T0, listed=0, fetched=0, stored=0, matched=0, skipped=0, error="capped")
    assert store.scan_window_start(pg, "arian_boundera") == date(2026, 9, 1)  # a scan with an error does not move the window
    sid, _ = store.begin_scan(pg, "arian_boundera", "schedule", T0 + timedelta(hours=1))
    store.finish_scan(pg, sid, now=T0 + timedelta(hours=1), listed=0, fetched=0, stored=0, matched=0, skipped=0)
    assert store.scan_window_start(pg, "arian_boundera") == date(2026, 11, 18)


def test_insert_is_idempotent_and_ids_are_reported_as_known(pg):
    assert store.insert_notice(pg, "arian_boundera", "g1", "t1", T0, parsed()) is True
    assert store.insert_notice(pg, "arian_boundera", "g1", "t1", T0, parsed()) is False
    assert store.known_message_ids(pg, "arian_boundera", ["g1", "g2"]) == {"g1"}
    assert store.known_message_ids(pg, "eddy_boundera", ["g1"]) == set()


def test_rule_1_original_message_id_gives_the_exact_delivery(pg):
    c = b.campaign("C1")
    d = b.person(c, email="pat@example.com")
    b.gmail_send(d, step=0, sent_at=T0 - timedelta(days=9), rfc_id="<first@mail.gmail.com>")
    second = b.gmail_send(d, step=1, sent_at=T0 - timedelta(days=5), rfc_id="<second@mail.gmail.com>", thread="t1")
    b.gmail_send(d, step=2, sent_at=T0 - timedelta(days=1), rfc_id="<third@mail.gmail.com>", thread="t1")
    store.insert_notice(pg, "arian_boundera", "g1", "tX", T0, parsed(msgid="second@mail.gmail.com"))
    assert store.match_unmatched(pg, "arian_boundera") == 1
    n = BounceNotice.objects.get()
    assert (n.match_rule, n.delivery_id, n.campaign_id, n.lead_id) == ("message_id", second.id, c.id, d.lead_id)
    assert n.message_id is not None


def test_rule_2_thread_then_rule_3_recipient_use_latest_send_before_the_notice(pg):
    c = b.campaign("C1")
    d = b.person(c, email="Pat@Example.com")
    early = b.gmail_send(d, step=0, sent_at=T0 - timedelta(days=3), thread="t7")
    b.gmail_send(d, step=1, sent_at=T0 + timedelta(days=2), thread="t7")  # after the notice: never chosen
    store.insert_notice(pg, "arian_boundera", "g1", "t7", T0, parsed())
    store.insert_notice(pg, "arian_boundera", "g2", "unrelated", T0, parsed())
    store.match_unmatched(pg, "arian_boundera")
    by_id = {n.gmail_message_id: n for n in BounceNotice.objects.all()}
    assert (by_id["g1"].match_rule, by_id["g1"].delivery_id) == ("thread", early.id)
    assert (by_id["g2"].match_rule, by_id["g2"].delivery_id) == ("recipient", early.id)


def test_sends_from_the_other_mailboxs_operators_are_not_matched(pg):
    c = b.campaign("C-eddy", owner="chukyjack")
    d = b.person(c, email="pat@example.com", operator="Chuka")
    b.gmail_send(d, sent_at=T0 - timedelta(days=1), mailbox="eddy_boundera")
    store.insert_notice(pg, "arian_boundera", "g1", "tX", T0, parsed())
    store.match_unmatched(pg, "arian_boundera")
    n = BounceNotice.objects.get()
    assert (n.match_rule, n.delivery_id, n.campaign_id, n.lead_id) == ("lead_only", None, None, d.lead_id)


def test_shared_address_links_latest_sender_or_nobody(pg):
    c = b.campaign("C1")
    d1 = b.person(c, email="shared@example.com")
    d2 = b.person(c, email="shared@example.com")
    store.insert_notice(pg, "arian_boundera", "g1", "tX", T0, parsed("shared@example.com"))
    assert store.match_unmatched(pg, "arian_boundera") == 0
    assert BounceNotice.objects.get().lead_id is None  # two Leads, no send: nobody
    newest = b.gmail_send(d2, sent_at=T0 - timedelta(hours=2), thread="t2")
    b.gmail_send(d1, sent_at=T0 - timedelta(days=4), thread="t3")
    assert store.match_unmatched(pg, "arian_boundera") == 1  # unmatched rows are retried
    assert BounceNotice.objects.get().delivery_id == newest.id


def _drip_message(lead, *, delivery_id, rfc_id):
    from crm.models import Message

    return Message.objects.create(
        lead=lead,
        source=Message.Source.GMAIL,
        external_id=f"arian_boundera:drip-{delivery_id}",
        direction=Message.Direction.OUTBOUND,
        sender="Arian",
        body="Body",
        sent_at=T0 - timedelta(days=1),
        thread_external_id="arian_boundera:tD",
        raw={"rfc_message_id": rfc_id, "delivery_id": delivery_id},
    )


def _assert_message_and_lead_only(lead, message):
    n = BounceNotice.objects.get()
    assert (n.match_rule, n.lead_id, n.message_id) == ("message_id", lead.id, message.id)
    assert n.delivery_id is None and n.campaign_id is None


def test_rule_1_ignores_a_drip_message_whose_delivery_number_collides(pg):
    other = b.person(b.campaign("C-other"), email="other@example.com")
    unrelated = b.gmail_send(other, sent_at=T0 - timedelta(days=2))
    drip_lead = b.person(b.campaign("C-drip", bound=False), email="pat@example.com")
    msg = _drip_message(drip_lead.lead, delivery_id=unrelated.id, rfc_id="<drip@mail.gmail.com>")
    store.insert_notice(pg, "arian_boundera", "g1", "tX", T0, parsed(msgid="drip@mail.gmail.com"))
    store.match_unmatched(pg, "arian_boundera")
    _assert_message_and_lead_only(drip_lead.lead, msg)


def test_rule_1_ignores_a_delivery_that_belongs_to_another_lead(pg):
    from crm.models import Message

    c = b.campaign("C1")
    other = b.person(c, email="other@example.com")
    unrelated = b.gmail_send(other, sent_at=T0 - timedelta(days=2))
    d = b.person(c, email="pat@example.com")
    own = b.gmail_send(d, sent_at=T0 - timedelta(days=1), rfc_id="<own@mail.gmail.com>")
    msg = Message.objects.get(raw__delivery_id=own.id)
    msg.raw = {**msg.raw, "delivery_id": unrelated.id}  # number collision; enrollment ids differ
    msg.save()
    store.insert_notice(pg, "arian_boundera", "g1", "tX", T0, parsed(msgid="own@mail.gmail.com"))
    store.match_unmatched(pg, "arian_boundera")
    _assert_message_and_lead_only(d.lead, msg)


def test_unknown_recipient_stays_stored_and_unlinked(pg):
    store.insert_notice(pg, "arian_boundera", "g1", "tX", T0, parsed("stranger@example.com"))
    assert store.match_unmatched(pg, "arian_boundera") == 0
    n = BounceNotice.objects.get()
    assert (n.lead_id, n.campaign_id, n.match_rule) == (None, None, "")


def test_insert_stores_a_parse_of_a_hostile_notice(pg):
    raw = (FIXTURES / "hard_no_mailbox.eml").read_bytes()
    raw = raw.replace(b"Status: 5.1.1", b"Status: 5.0.0 (permanent failure)\x00")
    raw = raw.replace(b"<CAExample123@mail.gmail.com>", b"<" + b"m" * 2000 + b"\x00@mail.gmail.com>")
    raw = raw.replace(b"smtp; 550-5.1.1 The", b"smtp; 550\x00-5.1.1 The" + b" word" * 200)
    raw = raw.replace(b"Subject: Rev5 deadlines", b"Subject: Rev5\x00 " + b"x" * 500)
    assert store.insert_notice(pg, "arian_boundera", "g1", "t1", T0, parse_bounce(raw)) is True
    n = BounceNotice.objects.get()
    assert n.status_code == "5.0.0"
    assert "\x00" not in n.diagnostic + n.original_subject + n.original_message_id
    assert (len(n.original_message_id), len(n.diagnostic), len(n.original_subject)) == (998, 300, 300)


def test_insert_truncates_every_value_to_its_column(pg):
    over = ParsedBounce(
        "p@" + "d" * 400, "hard", "5.1.1" + "9" * 30, "no_such_mailbox", "x" * 400, "m" * 1200, "s" * 400
    )
    assert store.insert_notice(pg, "a" * 40, "g" * 80, "t" * 80, T0, over) is True
    n = BounceNotice.objects.get()
    assert (len(n.mailbox), len(n.gmail_message_id), len(n.gmail_thread_id), len(n.recipient)) == (32, 64, 64, 320)
    assert (len(n.status_code), len(n.diagnostic), len(n.original_message_id), len(n.original_subject)) == (
        16, 300, 998, 300,
    )


def test_tables_ready_in_the_suite(pg):
    assert store.tables_ready(pg) is True


def test_last_scans_returns_the_latest_scan_per_mailbox(pg):
    first, _ = store.begin_scan(pg, "arian_boundera", "schedule", T0)
    store.finish_scan(
        pg, first, now=T0 + timedelta(minutes=1), listed=1, fetched=1, stored=1, matched=0, skipped=0,
        error="GmailAuthError",
    )
    later, _ = store.begin_scan(pg, "arian_boundera", "button", T0 + timedelta(hours=1))
    store.finish_scan(
        pg, later, now=T0 + timedelta(hours=1, minutes=2), listed=4, fetched=4, stored=3, matched=2, skipped=1
    )
    scans = store.last_scans(pg)
    # a mailbox that never scanned is absent; the page lists only the mailboxes it receives
    assert scans == {
        "arian_boundera": {
            "started_at": T0 + timedelta(hours=1),
            "finished_at": T0 + timedelta(hours=1, minutes=2),
            "error": "",
            "stored": 3,
            "triggered_by": "button",
        }
    }
