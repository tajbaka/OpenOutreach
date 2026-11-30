from pathlib import Path
import pytest
from campaign_dashboard.bounce_parser import classify, parse_bounce

FIX = Path(__file__).parent / "fixtures"
load = lambda name: (FIX / name).read_bytes()

def test_hard_bounce_is_fully_parsed():
    b = parse_bounce(load("hard_no_mailbox.eml"))
    assert (b.recipient, b.kind, b.status_code, b.reason) == ("pat.lee@example.com", "hard", "5.1.1", "no_such_mailbox")
    assert b.original_message_id == "CAExample123@mail.gmail.com"
    assert b.original_subject == "Rev5 deadlines"
    assert b.diagnostic.startswith("smtp; 550-5.1.1") and len(b.diagnostic) <= 300

def test_headers_only_original_and_mail_loop():
    b = parse_bounce(load("hard_mail_loop.eml"))
    assert (b.kind, b.status_code, b.reason, b.original_message_id) == ("hard", "5.4.14", "mail_loop", "CALoop456@mail.gmail.com")

def test_delay_is_soft():
    b = parse_bounce(load("soft_delayed.eml"))
    assert (b.kind, b.status_code, b.reason) == ("soft", "4.4.1", "unreachable")

def test_several_recipients_uses_the_first_failed_one():
    assert parse_bounce(load("two_recipients.eml")).recipient == "first@example.com"

@pytest.mark.parametrize("raw", [None, b"", b"\xff\xfe not mime at all", b"Content-Type: multipart/report; boundary=x\n\n--x\n"])
def test_non_reports_and_broken_input_return_none(raw):
    assert parse_bounce(load("not_a_bounce.eml") if raw is None else raw) is None

def test_x_failed_recipients_header_alone_is_enough():
    raw = (b"From: mailer-daemon@example.com\nSubject: Undeliverable\n"
           b"X-Failed-Recipients: Sam@Example.com\nContent-Type: text/plain\n\n550 5.1.1 unknown user\n")
    b = parse_bounce(raw)
    assert (b.recipient, b.kind, b.status_code, b.original_message_id) == ("sam@example.com", "hard", "5.1.1", "")

@pytest.mark.parametrize("action,status,diag,expected", [
    ("failed", "5.1.1", "", ("hard", "no_such_mailbox")),
    ("failed", "5.1.10", "", ("hard", "no_such_mailbox")),
    ("failed", "5.1.3", "", ("hard", "no_such_mailbox")),
    ("failed", "5.7.1", "", ("hard", "policy_block")),
    ("failed", "5.4.1", "", ("hard", "policy_block")),
    ("failed", "5.4.14", "", ("hard", "mail_loop")),
    ("failed", "5.0.0", "554 Hop count exceeded - possible mail loop", ("hard", "mail_loop")),
    ("failed", "5.2.2", "", ("hard", "mailbox_full")),
    ("delayed", "4.2.2", "", ("soft", "mailbox_full")),
    ("delayed", "4.4.4", "", ("soft", "unreachable")),
    ("", "5.9.9", "", ("hard", "other")),
    ("", "", "", ("soft", "other")),
])
def test_classify(action, status, diag, expected):
    assert classify(action, status, diag) == expected
