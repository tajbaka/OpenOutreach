import base64
from datetime import date

import httpx
import pytest

from campaign_dashboard.gmail_api import GmailAuthError, GmailReadonly, bounce_query


def client(handler):
    return GmailReadonly(
        client_id="cid",
        client_secret="cs",
        refresh_token="rt",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_only_reads_gmail_and_pages_through_the_list():
    seen = []

    def handler(req):
        seen.append((req.method, req.url.host, req.url.path))
        if req.url.host == "oauth2.googleapis.com":
            assert b"grant_type=refresh_token" in req.content
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        assert req.headers["authorization"] == "Bearer at"
        if req.url.path.endswith("/messages"):
            assert req.url.params["includeSpamTrash"] == "true"
            if "pageToken" not in req.url.params:
                return httpx.Response(200, json={"messages": [{"id": "a"}], "nextPageToken": "p2"})
            return httpx.Response(200, json={"messages": [{"id": "b"}]})
        if req.url.path.endswith("/messages/a"):
            assert req.url.params["format"] == "raw"
            return httpx.Response(
                200,
                json={
                    "id": "a",
                    "threadId": "t",
                    "internalDate": "1790000000000",
                    "raw": base64.urlsafe_b64encode(b"From: x\n\nhi").decode(),
                },
            )
        return httpx.Response(200, json={"emailAddress": "Ariant@Boundera.io"})

    g = client(handler)
    assert g.profile_email() == "ariant@boundera.io"
    assert g.list_message_ids("q") == ["a", "b"]
    m = g.get_raw("a")
    assert (m.thread_id, m.internal_ms, m.raw) == ("t", 1790000000000, b"From: x\n\nhi")
    assert all(method == "GET" for method, host, _ in seen if host == "gmail.googleapis.com")
    assert sum(1 for _, host, _ in seen if host == "oauth2.googleapis.com") == 1  # token is reused


def test_rejected_refresh_token_raises_auth_error():
    g = client(lambda req: httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(GmailAuthError):
        g.profile_email()


def test_query_covers_senders_subjects_and_date():
    q = bounce_query(date(2026, 9, 1))
    assert q.startswith("after:2026/09/01 (") and "from:mailer-daemon" in q and "from:postmaster" in q
    assert 'subject:"delivery status notification"' in q and "subject:undeliverable" in q
