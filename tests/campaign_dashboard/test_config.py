from campaign_dashboard.config import MAILBOXES
from gmail.auth import GMAIL_ACCOUNTS, GMAIL_OPERATOR_MAPPING


def test_mailboxes_mirror_the_sender_configuration():
    assert set(MAILBOXES) == set(GMAIL_ACCOUNTS)
    for key, box in MAILBOXES.items():
        assert set(box.addresses) == set(GMAIL_ACCOUNTS[key].delivery_aliases)
        assert set(box.operators) == {op for op, m in GMAIL_OPERATOR_MAPPING.items() if m["gmail_account"] == key}
