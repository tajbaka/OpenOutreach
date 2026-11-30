import json
import os
import stat
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from email_bounces.management.commands import dashboard_gmail_consent as consent

READONLY = "https://www.googleapis.com/auth/gmail.readonly"
SECRET = "refresh-token-value-123"
TOKEN_NAME = "dashboard-readonly-arian_boundera.token"


class FakeFlow:
    built_with = None
    run_kwargs = None
    started = False
    creds = None

    @classmethod
    def from_client_secrets_file(cls, path, scopes):
        cls.built_with = (path, list(scopes))
        return cls()

    def run_local_server(self, **kwargs):
        FakeFlow.started = True
        FakeFlow.run_kwargs = kwargs
        return FakeFlow.creds


@pytest.fixture
def env(tmp_path, monkeypatch):
    data = tmp_path / "gmail"
    data.mkdir()
    (data / "dashboard-oauth-client.json").write_text(json.dumps({"installed": {"client_id": "dashboard.example.com"}}))
    (data / "oauth-client.json").write_text(json.dumps({"installed": {"client_id": "senders.example.com"}}))
    monkeypatch.setattr("gmail.auth.GMAIL_DATA_DIR", data)
    monkeypatch.setattr("gmail.auth.DEFAULT_CLIENT_SECRET_PATH", data / "oauth-client.json")
    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow", FakeFlow)
    FakeFlow.built_with = FakeFlow.run_kwargs = None
    FakeFlow.started = False
    FakeFlow.creds = SimpleNamespace(refresh_token=SECRET, scopes=[READONLY])
    monkeypatch.setattr(consent, "_profile_address", lambda creds: "ariant@getboundera.com")
    return data


def run(*args):
    out = []

    class Out:
        def write(self, text):
            out.append(text)

        def flush(self):
            pass

    call_command("dashboard_gmail_consent", *args, stdout=Out())
    return "".join(out)


def test_requests_only_the_readonly_scope(env):
    run("--account", "arian_boundera")
    assert FakeFlow.built_with[1] == [READONLY]
    assert FakeFlow.run_kwargs["access_type"] == "offline"
    assert FakeFlow.run_kwargs["prompt"] == "consent"


def test_writes_a_private_token_file_and_never_prints_the_token(env):
    output = run("--account", "arian_boundera")
    token = env / TOKEN_NAME
    assert token.read_text() == SECRET
    assert stat.S_IMODE(os.stat(token).st_mode) == 0o600
    assert SECRET not in output
    assert "GMAIL_READONLY_REFRESH_TOKEN_ARIAN_BOUNDERA" in output
    assert f"vercel env add GMAIL_READONLY_REFRESH_TOKEN_ARIAN_BOUNDERA production --sensitive < {token}" in output


def test_refuses_a_different_mailbox(env, monkeypatch):
    monkeypatch.setattr(consent, "_profile_address", lambda creds: "someone@example.com")
    with pytest.raises(CommandError):
        run("--account", "arian_boundera")
    assert not (env / TOKEN_NAME).exists()


@pytest.mark.parametrize(
    "creds",
    [
        SimpleNamespace(refresh_token=SECRET, scopes=[READONLY, "https://www.googleapis.com/auth/gmail.send"]),
        SimpleNamespace(refresh_token=SECRET, scopes=["https://www.googleapis.com/auth/gmail.send"]),
        SimpleNamespace(refresh_token=SECRET, scopes=None),
        SimpleNamespace(refresh_token=None, scopes=[READONLY]),
    ],
)
def test_refuses_extra_scopes_or_a_missing_refresh_token(env, creds):
    FakeFlow.creds = creds
    with pytest.raises(CommandError):
        run("--account", "arian_boundera")
    assert not (env / TOKEN_NAME).exists()


def test_refuses_the_senders_oauth_client(env):
    with pytest.raises(CommandError):
        run("--account", "arian_boundera", "--client-secrets", str(env / "oauth-client.json"))
    assert not FakeFlow.started
    assert FakeFlow.built_with is None


def test_refuses_an_unknown_account(env):
    with pytest.raises(CommandError):
        run("--account", "nobody")
    assert not FakeFlow.started


def test_refuses_a_copy_of_the_senders_oauth_client(env, tmp_path):
    copy = tmp_path / "elsewhere" / "client.json"
    copy.parent.mkdir()
    copy.write_text((env / "oauth-client.json").read_text())
    with pytest.raises(CommandError):
        run("--account", "arian_boundera", "--client-secrets", str(copy))
    assert not FakeFlow.started


def test_private_write_never_exposes_the_token_under_a_looser_existing_mode(tmp_path, monkeypatch):
    token = tmp_path / TOKEN_NAME
    token.write_text("an older and longer token value")
    os.chmod(token, 0o644)
    modes = []
    real_fdopen = os.fdopen

    def fdopen(descriptor, *args, **kwargs):
        modes.append(stat.S_IMODE(os.fstat(descriptor).st_mode))
        return real_fdopen(descriptor, *args, **kwargs)

    monkeypatch.setattr(consent.os, "fdopen", fdopen)
    consent._write_private(token, SECRET)
    assert modes == [0o600]
    assert token.read_text() == SECRET
    assert stat.S_IMODE(os.stat(token).st_mode) == 0o600
