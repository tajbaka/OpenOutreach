from campaign_dashboard import auth

SECRET = "s" * 32


def test_password_needs_exact_match_and_a_long_expected_value():
    assert auth.password_ok("correct horse battery", "correct horse battery")
    assert not auth.password_ok("correct horse batterx", "correct horse battery")
    assert not auth.password_ok("short", "short")


def test_cookie_round_trip_expiry_and_tampering():
    c = auth.issue_cookie(SECRET, now=1_000)
    assert auth.cookie_valid(c, SECRET, now=1_000 + auth.COOKIE_MAX_AGE - 1)
    assert not auth.cookie_valid(c, SECRET, now=1_000 + auth.COOKIE_MAX_AGE + 1)
    assert not auth.cookie_valid(c, "t" * 32, now=1_000)
    expiry, sig = c.split(".")
    assert not auth.cookie_valid(f"{int(expiry) + 999}.{sig}", SECRET, now=1_000)
    for junk in ("", "abc", "1.2.3", "x.y"):
        assert not auth.cookie_valid(junk, SECRET, now=1_000)


def test_cron_header():
    assert auth.cron_authorized("Bearer " + "k" * 20, "k" * 20)
    assert not auth.cron_authorized("Bearer " + "k" * 20, "j" * 20)
    assert not auth.cron_authorized("Bearer short", "short")
    assert not auth.cron_authorized("", "k" * 20)
