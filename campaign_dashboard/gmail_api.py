"""Read-only Gmail REST client. Only GETs to Gmail and the token POST to Google."""

import base64
from dataclasses import dataclass
from datetime import date

import httpx

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
_TIMEOUT = 20


class GmailAuthError(Exception):
    pass


@dataclass(frozen=True)
class RawMessage:
    id: str
    thread_id: str
    internal_ms: int
    raw: bytes


def bounce_query(after: date) -> str:
    return (
        f"after:{after:%Y/%m/%d} (from:mailer-daemon OR from:postmaster OR subject:undeliverable "
        'OR subject:"delivery status notification" OR subject:"delivery failure" '
        'OR subject:"returned mail" OR subject:"failure notice" OR subject:"could not be delivered" '
        'OR subject:"delivery has failed" OR subject:"address not found")'
    )


class GmailReadonly:
    def __init__(self, *, client_id: str, client_secret: str, refresh_token: str, http: httpx.Client):
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._http = http
        self._access_token = ""

    def _token(self) -> str:
        if not self._access_token:
            response = self._http.post(
                _TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": self._refresh_token,
                },
                timeout=_TIMEOUT,
            )
            if response.status_code in (400, 401):
                raise GmailAuthError()
            response.raise_for_status()
            self._access_token = response.json()["access_token"]
        return self._access_token

    def _get(self, path: str, params: dict | None = None) -> dict:
        response = self._http.get(
            f"{_GMAIL}{path}",
            params=params,
            headers={"Authorization": f"Bearer {self._token()}"},
            timeout=_TIMEOUT,
        )
        response.raise_for_status()
        return response.json()

    def profile_email(self) -> str:
        return self._get("/profile")["emailAddress"].lower()

    def list_message_ids(self, query: str) -> list[str]:
        ids: list[str] = []
        page_token = ""
        while True:
            params = {"q": query, "maxResults": 500, "includeSpamTrash": "true"}
            if page_token:
                params["pageToken"] = page_token
            data = self._get("/messages", params)
            ids.extend(m["id"] for m in data.get("messages", []))
            page_token = data.get("nextPageToken", "")
            if not page_token:
                return ids

    def get_raw(self, message_id: str) -> RawMessage:
        data = self._get(f"/messages/{message_id}", {"format": "raw"})
        raw = data["raw"]
        return RawMessage(
            id=data["id"],
            thread_id=data["threadId"],
            internal_ms=int(data["internalDate"]),
            raw=base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)),
        )
