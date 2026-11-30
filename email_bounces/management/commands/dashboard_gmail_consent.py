"""One-time read-only Gmail consent for the campaign dashboard, one mailbox at a time.

Writes only the refresh token to data/gmail/dashboard-readonly-<key>.token (mode 0600).
It never reads or writes the sender token files, and never prints the token.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from campaign_dashboard.config import MAILBOXES
from gmail import auth as gmail_auth

READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
CLIENT_FILE_NAME = "dashboard-oauth-client.json"


def _profile_address(creds) -> str:
    """Return the mailbox address the credentials belong to (one read-only profile request)."""
    from googleapiclient.discovery import build

    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    return service.users().getProfile(userId="me").execute().get("emailAddress", "")


def _same_file(left: Path, right: Path) -> bool:
    if left.exists() and right.exists():
        return left.samefile(right)
    return left.resolve() == right.resolve()


def _client_id(path: Path) -> str:
    """The OAuth client id inside a client JSON file, or "" when it cannot be read."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    section = data.get("installed") or data.get("web") or {}
    return str(section.get("client_id", "")) if isinstance(section, dict) else ""


def _is_senders_client(path: Path, senders: Path) -> bool:
    if _same_file(path, senders):
        return True
    if not (path.is_file() and senders.is_file()):
        return False
    client_id = _client_id(path)
    return bool(client_id) and client_id == _client_id(senders)


def _write_private(path: Path, value: str) -> None:
    # a new file is created with mode 0600, so an older looser file never holds the token
    path.unlink(missing_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(value)
    os.chmod(path, 0o600)


class Command(BaseCommand):
    help = "Grant the campaign dashboard read-only Gmail access to one mailbox."

    def add_arguments(self, parser):
        parser.add_argument("--account", required=True, help="Mailbox key: arian_boundera or eddy_boundera.")
        parser.add_argument(
            "--client-secrets",
            default=None,
            help="Dashboard OAuth desktop client JSON (default: data/gmail/dashboard-oauth-client.json).",
        )
        parser.add_argument("--port", type=int, default=0, help="Local callback port. 0 lets the library choose.")

    def handle(self, *args, **options):
        mailbox = MAILBOXES.get(options["account"])
        if mailbox is None:
            raise CommandError(f"Unknown account. Use one of: {', '.join(sorted(MAILBOXES))}")

        data_dir = Path(gmail_auth.GMAIL_DATA_DIR)
        secrets_path = Path(options["client_secrets"] or data_dir / CLIENT_FILE_NAME).expanduser()
        if _is_senders_client(secrets_path, Path(gmail_auth.DEFAULT_CLIENT_SECRET_PATH)):
            raise CommandError("Use a separate read-only OAuth client, not the senders' client.")
        if not secrets_path.is_file():
            raise CommandError(f"OAuth client JSON not found: {secrets_path}")

        try:
            from google_auth_oauthlib import flow as oauth_flow
        except ImportError as exc:
            raise CommandError(
                "Missing Gmail OAuth dependencies. Run `.venv/bin/pip install -r requirements/local.txt`."
            ) from exc

        flow = oauth_flow.InstalledAppFlow.from_client_secrets_file(str(secrets_path), [READONLY_SCOPE])
        creds = flow.run_local_server(port=options["port"], access_type="offline", prompt="consent")

        if set(creds.scopes or ()) != {READONLY_SCOPE}:
            raise CommandError("Google granted scopes other than read-only Gmail. Nothing was saved.")
        if not creds.refresh_token:
            raise CommandError("Google returned no refresh token. Nothing was saved; run the command again.")
        if _profile_address(creds).strip().lower() not in mailbox.addresses:
            raise CommandError(f"The signed-in Google account is not the {mailbox.key} mailbox. Nothing was saved.")

        data_dir.mkdir(parents=True, exist_ok=True)
        token_file = data_dir / f"dashboard-readonly-{mailbox.key}.token"
        _write_private(token_file, creds.refresh_token)

        self.stdout.write(f"Saved the read-only refresh token to {token_file} (mode 0600).")
        self.stdout.write(f"Vercel variable: {mailbox.token_env}")
        self.stdout.write(f"vercel env add {mailbox.token_env} production --sensitive < {token_file}")
        self.stdout.write("Delete the token file after the variable is set.")
