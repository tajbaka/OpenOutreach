import re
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


import time
from campaign_dashboard import bounce_parser


def _timed(raw, limit):
    start = time.perf_counter()
    result = bounce_parser.parse_bounce(raw)
    assert time.perf_counter() - start < limit
    return result


def test_long_x_failed_recipients_token_is_bounded():
    raw = b"From: a@example.com\nX-Failed-Recipients: " + b"a" * 200_000 + b"\nContent-Type: text/plain\n\nbody\n"
    assert _timed(raw, 1) is None


def test_long_final_recipient_token_is_bounded():
    raw = load("hard_no_mailbox.eml").replace(b"Pat.Lee@example.com", b"a" * 200_000)
    assert _timed(raw, 1) is None


def test_oversized_notice_is_parsed_from_its_first_megabyte():
    attachment = (
        b"--b1\nContent-Type: application/pdf\nContent-Transfer-Encoding: base64\n\n"
        + (b"A" * 76 + b"\n") * (bounce_parser.MAX_NOTICE_BYTES // 77 + 2000)
    )
    raw = load("hard_no_mailbox.eml").replace(b"--b1--", attachment + b"--b1--")
    assert len(raw) > bounce_parser.MAX_NOTICE_BYTES
    b = _timed(raw, 5)
    assert (b.recipient, b.status_code, b.original_message_id) == (
        "pat.lee@example.com", "5.1.1", "CAExample123@mail.gmail.com",
    )


def test_oversized_input_with_nothing_usable_is_none():
    assert bounce_parser.parse_bounce(b"a" * (bounce_parser.MAX_NOTICE_BYTES + 1)) is None


def test_deeply_nested_multipart_does_not_raise():
    depth = 2000
    raw = b"Content-Type: multipart/report; boundary=b0\n\n"
    for i in range(depth):
        raw += f"--b{i}\nContent-Type: multipart/mixed; boundary=b{i + 1}\n\n".encode()
    assert len(raw) < bounce_parser.MAX_NOTICE_BYTES
    _timed(raw, 5)


WIDTHS = {"recipient": 320, "kind": 8, "status_code": 16, "reason": 24, "diagnostic": 300,
          "original_message_id": 998, "original_subject": 300}
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _hostile(**swap):
    raw = load("hard_no_mailbox.eml")
    for old, new in swap.items():
        raw = raw.replace(old.encode(), new)
    return raw


@pytest.mark.parametrize("raw,status", [
    (_hostile(**{"Status: 5.1.1": b"Status: 5.0.0 (permanent failure)"}), "5.0.0"),
    (_hostile(**{"<CAExample123@mail.gmail.com>": b"<" + b"m" * 2000 + b"@mail.gmail.com>"}), "5.1.1"),
    (_hostile(**{"Status: 5.1.1": b"Status: 5.1.1\x00\x07x"}), "5.1.1"),
    (_hostile(**{"smtp; 550-5.1.1 The": b"smtp; 550\x00-5.1.1\x01 The\x7f"}), "5.1.1"),
    (_hostile(**{"Subject: Rev5 deadlines": b"Subject: Rev5\x00 dead\x02lines"}), "5.1.1"),
    (_hostile(**{"rfc822; Pat.Lee@example.com": b"rfc822; pat@" + b"d" * 400 + b".example.com"}), "5.1.1"),
    (_hostile(**{"Status: 5.1.1": b"Status: " + b"9" * 40}), "5.1.1"),
], ids=["commented-status", "long-message-id", "control-in-status", "control-in-diagnostic",
        "control-in-subject", "long-recipient", "no-code-in-status"])
def test_hostile_values_fit_their_columns(raw, status):
    b = parse_bounce(raw)
    assert b is not None and b.status_code == status
    for field, width in WIDTHS.items():
        value = getattr(b, field)
        assert len(value) <= width, field
        assert not _CONTROL.search(value), field


def test_x_failed_recipients_without_action_or_code_is_a_hard_failure():
    raw = (b"From: mailer-daemon@example.com\nSubject: Undeliverable\n"
           b"X-Failed-Recipients: sam@example.com\nContent-Type: text/plain\n\nThe address could not be reached.\n")
    b = parse_bounce(raw)
    assert (b.recipient, b.kind, b.status_code, b.reason) == ("sam@example.com", "hard", "", "other")
