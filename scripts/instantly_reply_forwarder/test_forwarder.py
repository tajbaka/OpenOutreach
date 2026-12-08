import copy
from datetime import timedelta
from email import policy
import base64
from pathlib import Path
import tempfile
import unittest

import instantly_reply_forwarder as f

MESSAGE_ID = "11111111-1111-4111-8111-111111111111"
THREAD_ID = "22222222-2222-4222-8222-222222222222"
BASELINE = f.date("2026-12-01T00:00:00Z")


def reply():
    return {"id": MESSAGE_ID, "campaign_id": f.CAMPAIGN, "organization_id": f.ORGANIZATION,
            "ue_type": 2, "eaccount": sorted(f.SENDERS)[0], "is_auto_reply": 0,
            "timestamp_created": "2026-12-07T15:00:05Z", "timestamp_email": "2026-12-07T15:00:00Z",
            "from_address_email": "prospect@example.com", "lead": "prospect@example.com",
            "thread_id": THREAD_ID, "subject": "Re: New Federal Contract",
            "body": {"text": "Yes, send it over.\n"}, "attachment_json": None}


class FakeGmail:
    def __init__(self, failure=None):
        self.failure = failure
        self.creates = 0
        self.submissions = 0

    def create_draft(self, msg):
        self.creates += 1
        if self.failure == "create":
            raise TimeoutError()
        return "draft1"

    def check_draft(self, draft_id, expected):
        if self.failure == "draft":
            raise f.Stop("changed_draft")

    def send_draft(self, draft_id):
        self.submissions += 1
        if self.failure == "send":
            raise TimeoutError()
        return {"id": "gmail1", "threadId": "thread1"}

    def check_sent(self, sent, expected):
        if self.failure == "readback":
            raise TimeoutError()
        return ["SENT", "INBOX"]


class ForwarderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = f.Ledger(Path(self.tmp.name))
        self.ledger.set("baseline", f.stamp(BASELINE))
        self.ledger.set("watermark", f.stamp(BASELINE))

    def tearDown(self):
        self.ledger.db.close()
        self.tmp.cleanup()

    def test_reply_can_qualify_only_with_prior_campaign_send(self):
        email = reply()
        self.assertIsNone(f.classify(email, BASELINE, f.SENDERS))
        sent = {**email, "ue_type": 1, "timestamp_email": "2026-12-07T14:00:00Z",
                "to_address_email_list": "prospect@example.com"}
        self.assertTrue(f.matches_prior_outreach(email, sent))
        for key, value in [("ue_type", 3), ("campaign_id", None), ("thread_id", "different"),
                           ("organization_id", "other"), ("eaccount", "other@example.com"),
                           ("to_address_email_list", "other@example.com"),
                           ("timestamp_email", "2026-12-07T16:00:00Z")]:
            with self.subTest(key=key):
                self.assertFalse(f.matches_prior_outreach(email, {**sent, key: value}))

    def test_warmup_automated_own_and_historical_emails_are_excluded(self):
        for changes in [
            {"campaign_id": None}, {"organization_id": "other"}, {"ue_type": 1},
            {"is_auto_reply": 1}, {"from_address_email": "mailer-daemon@example.com"},
            {"from_address_email": f.DESTINATION}, {"from_address_email": sorted(f.SENDERS)[0]},
            {"subject": "Re: Automatic reply: New Federal Contract"},
            {"subject": "Undeliverable: New Federal Contract"},
            {"timestamp_email": "2026-11-30T23:00:00Z"},
        ]:
            with self.subTest(changes=changes):
                self.assertIsNotNone(f.classify({**reply(), **changes}, BASELINE, f.SENDERS))

    def test_missing_evidence_and_incomplete_body_are_held(self):
        for changes in [{"is_auto_reply": None}, {"eaccount": "unknown@example.com"},
                        {"thread_id": None}, {"lead": None}, {"from_address_email": None},
                        {"timestamp_email": None}, {"body_fallback_reason": "unavailable"}]:
            with self.subTest(changes=changes):
                with self.assertRaises(f.Hold):
                    f.classify({**reply(), **changes}, BASELINE, f.SENDERS)

    def test_negative_human_reply_is_still_notified(self):
        email = {**reply(), "body": {"text": "No thanks. Please remove me."}}
        self.assertIsNone(f.classify(email, BASELINE, f.SENDERS))

    def test_opaque_thread_reply_is_verified_and_copied_once(self):
        thread_id = "0b-testThread_9-f"
        email = {**reply(), "thread_id": thread_id}
        sent = {**email, "ue_type": 1, "timestamp_email": "2026-12-07T14:00:00Z",
                "to_address_email_list": email["lead"]}
        searches = []
        api = f.Instantly("test-only")

        def get(path, params=None):
            if path == "emails/" + MESSAGE_ID:
                return email
            self.assertEqual(path, "emails")
            if params["email_type"] == "received":
                return {"items": [{"id": MESSAGE_ID}]}
            self.assertEqual(params["email_type"], "sent")
            searches.append(params["search"])
            return {"items": [sent]}

        api.get = get
        gmail = FakeGmail()
        f.run_once(api, self.ledger, f.SENDERS, lambda: gmail)
        f.run_once(api, self.ledger, f.SENDERS, lambda: gmail)
        self.assertEqual(searches, ["thread:" + thread_id])
        self.assertEqual(gmail.submissions, 1)
        self.assertEqual(self.ledger.row(MESSAGE_ID)["state"], "sent")

    def test_invalid_thread_ids_are_held_before_thread_lookup(self):
        for thread_id in [None, "", 123, "thread:other", "a b", "a\nb", "x" * 256]:
            with self.subTest(thread_id=thread_id):
                with self.assertRaises(f.Hold):
                    f.classify({**reply(), "thread_id": thread_id}, BASELINE, f.SENDERS)

    def test_copy_has_fixed_recipient_and_no_prospect_reply_to(self):
        msg = f.notification(reply())
        self.assertEqual(str(msg["To"]), f.DESTINATION)
        self.assertTrue(str(msg["Subject"]).startswith("[Instantly reply]"))
        self.assertIsNone(msg["Reply-To"])
        self.assertIn("Yes, send it over.", msg.get_content())
        encoded = base64.urlsafe_b64encode(msg.as_bytes(policy=policy.SMTP)).decode()
        self.assertEqual(f.fingerprint(msg), f.fingerprint(f.parse_raw(encoded)))

    def test_html_is_text_only_and_attachments_are_disclosed(self):
        email = {**reply(), "body": {"html": "<style>secret</style><p>Hello</p><img src='https://tracker.invalid/'><script>alert(1)</script>"},
                 "attachment_json": {"files": [{"filename": "proposal.pdf"}]}}
        msg = f.notification(email)
        self.assertIn("Hello", msg.get_content())
        self.assertIn("proposal.pdf", msg.get_content())
        self.assertNotIn("tracker.invalid", msg.get_content())
        self.assertNotIn("alert(1)", msg.get_content())
        self.assertFalse(msg.is_multipart())

    def test_header_injection_cannot_add_recipients(self):
        msg = f.notification({**reply(), "subject": "Hello\r\nBcc: thief@example.com"})
        self.assertIsNone(msg["Bcc"])
        self.assertEqual(f.addresses(str(msg["To"])), {f.DESTINATION})
        msg["Cc"] = "thief@example.com"
        with self.assertRaises(f.Stop):
            f.fingerprint(msg)

    def test_success_is_submitted_once_even_after_rediscovery(self):
        self.ledger.enqueue(MESSAGE_ID)
        gmail = FakeGmail()
        msg = f.notification(reply())
        self.assertTrue(f.deliver(self.ledger, MESSAGE_ID, msg, gmail))
        self.ledger.enqueue(MESSAGE_ID)
        self.assertFalse(f.deliver(self.ledger, MESSAGE_ID, msg, gmail))
        self.assertEqual(gmail.submissions, 1)
        self.assertEqual(self.ledger.row(MESSAGE_ID)["state"], "sent")

    def test_ambiguous_send_and_readback_failure_are_never_retried(self):
        for failure in ["send", "readback"]:
            with self.subTest(failure=failure):
                email_id = "33333333-3333-4333-8333-33333333333" + ("1" if failure == "send" else "2")
                self.ledger.enqueue(email_id)
                gmail = FakeGmail(failure)
                msg = f.notification({**reply(), "id": email_id})
                with self.assertRaises(f.Stop):
                    f.deliver(self.ledger, email_id, msg, gmail)
                self.assertEqual(self.ledger.row(email_id)["state"], "uncertain")
                self.assertFalse(f.deliver(self.ledger, email_id, msg, gmail))
                self.assertEqual(gmail.submissions, 1)

    def test_changed_draft_or_create_timeout_never_send(self):
        for failure in ["draft", "create"]:
            with self.subTest(failure=failure):
                email_id = "44444444-4444-4444-8444-44444444444" + ("1" if failure == "draft" else "2")
                self.ledger.enqueue(email_id)
                gmail = FakeGmail(failure)
                msg = f.notification({**reply(), "id": email_id})
                with self.assertRaises(f.Stop):
                    f.deliver(self.ledger, email_id, msg, gmail)
                self.assertEqual(self.ledger.row(email_id)["state"], "draft_hold")
                self.assertEqual(gmail.submissions, 0)
                self.assertFalse(f.deliver(self.ledger, email_id, msg, gmail))

    def test_crash_states_are_never_resubmitted(self):
        for state in ["preparing", "draft_ready", "sending", "sent_unverified", "uncertain"]:
            self.ledger.enqueue(MESSAGE_ID)
            self.ledger.mark(MESSAGE_ID, state)
            gmail = FakeGmail()
            self.assertFalse(f.deliver(self.ledger, MESSAGE_ID, f.notification(reply()), gmail))
            self.assertEqual(gmail.creates, 0)

    def test_partial_pagination_keeps_watermark_and_recovers_ids(self):
        class API:
            fail = True
            def pages(self, **params):
                yield [{"id": MESSAGE_ID}]
                if self.fail:
                    raise TimeoutError()
                yield [{"id": THREAD_ID}]
        api = API()
        before = self.ledger.get("watermark")
        with self.assertRaises(TimeoutError):
            f.discover(api, self.ledger, BASELINE)
        self.assertEqual(self.ledger.get("watermark"), before)
        self.assertIsNotNone(self.ledger.row(MESSAGE_ID))
        api.fail = False
        f.discover(api, self.ledger, BASELINE)
        self.assertEqual(self.ledger.summary(), {"pending": 2})
        self.assertGreater(f.date(self.ledger.get("watermark")), BASELINE)

    def test_reply_without_prior_send_stays_pending_without_gmail_access(self):
        class API:
            def pages(self, **params):
                yield [{"id": MESSAGE_ID}]
            def full_email(self, email_id):
                return reply()
            def verify_thread(self, email):
                raise f.Hold("no_matching_prior_campaign_send")
        def fail_if_called():
            self.fail("Gmail must not be opened")
        f.run_once(API(), self.ledger, f.SENDERS, fail_if_called)
        self.assertEqual(self.ledger.row(MESSAGE_ID)["state"], "pending")
        self.assertGreater(f.date(self.ledger.row(MESSAGE_ID)["next_try"]), f.now())

    def test_overlap_lock_rejects_second_process(self):
        directory = Path(self.tmp.name)
        with f.process_lock(directory):
            with self.assertRaises(f.Stop):
                with f.process_lock(directory):
                    pass

    def test_multiple_replies_in_one_thread_each_get_one_copy(self):
        second_id = "55555555-5555-4555-8555-555555555555"
        class API:
            def pages(self, **params):
                yield [{"id": MESSAGE_ID}, {"id": second_id}]
            def full_email(self, email_id):
                return {**reply(), "id": email_id}
            def verify_thread(self, email):
                pass
        gmail = FakeGmail()
        f.run_once(API(), self.ledger, f.SENDERS, lambda: gmail)
        f.run_once(API(), self.ledger, f.SENDERS, lambda: gmail)
        self.assertEqual(gmail.submissions, 2)
        self.assertEqual(self.ledger.summary(), {"sent": 2})

    def test_database_reopen_preserves_duplicate_and_uncertain_guards(self):
        self.ledger.enqueue(MESSAGE_ID)
        self.ledger.mark(MESSAGE_ID, "uncertain", draft_id="draft1")
        self.ledger.db.close()
        self.ledger = f.Ledger(Path(self.tmp.name))
        self.ledger.enqueue(MESSAGE_ID)
        gmail = FakeGmail()
        self.assertFalse(f.deliver(self.ledger, MESSAGE_ID, f.notification(reply()), gmail))
        self.assertEqual(gmail.submissions, 0)

    def test_repeated_api_cursor_is_rejected(self):
        api = f.Instantly("test-only")
        api.get = lambda path, params: {"items": [], "next_starting_after": "same"}
        with self.assertRaises(f.Stop):
            list(api.pages(campaign_id=f.CAMPAIGN))


if __name__ == "__main__":
    unittest.main()
