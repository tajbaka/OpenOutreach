import pytest
from django.db import IntegrityError, connection
from django.utils import timezone
from email_bounces.models import BounceNotice, BounceScan

def _notice(**over):
    base = dict(mailbox="arian_boundera", gmail_message_id="m1", received_at=timezone.now(),
                recipient="a@example.com", kind="hard", reason="no_such_mailbox")
    return BounceNotice.objects.create(**{**base, **over})

def test_same_mailbox_and_message_is_rejected(db):
    _notice()
    with pytest.raises(IntegrityError):
        _notice()

def test_same_message_id_in_other_mailbox_is_allowed(db):
    _notice()
    _notice(mailbox="eddy_boundera")
    assert BounceNotice.objects.count() == 2

def test_only_one_unfinished_scan_per_mailbox(db):
    BounceScan.objects.create(mailbox="arian_boundera", triggered_by="button", started_at=timezone.now())
    with pytest.raises(IntegrityError):
        BounceScan.objects.create(mailbox="arian_boundera", triggered_by="schedule", started_at=timezone.now())

def test_raw_insert_needs_only_the_required_columns(db):
    if connection.vendor != "postgresql":
        pytest.skip("database defaults are checked by the isolated dashboard PostgreSQL suite")
    with connection.cursor() as cur:
        cur.execute("INSERT INTO email_bounces_bouncenotice (mailbox, gmail_message_id, received_at,"
                    " recipient, kind, reason) VALUES ('arian_boundera','m9',now(),'a@example.com','hard','other')")
        cur.execute("INSERT INTO email_bounces_bouncescan (mailbox, triggered_by, started_at)"
                    " VALUES ('arian_boundera','button',now())")
    row = BounceNotice.objects.get(gmail_message_id="m9")
    assert (row.status_code, row.match_rule, row.lead_id) == ("", "", None) and row.created_at
