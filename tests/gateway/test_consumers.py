import json
from unittest.mock import Mock

import pytest

from outreach_gateway import status
from outreach_gateway.app import App, Config
from outreach_gateway.permissions import DATABASE_VARS
from outreach_gateway.relay import KEYS, ROUTES
from test_gateway import invoke

TOKENS = {name: name + "-" + "x" * 40 for name in KEYS}


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(status.psycopg, "connect", Mock(side_effect=AssertionError("No live DB")))
    instance = App(Config(TOKENS, {name: "fake-" + name for name in DATABASE_VARS}), probe=lambda *_: None)
    yield instance
    instance.close()


@pytest.mark.parametrize("scope", KEYS)
def test_keys_only_authorize_their_scope(app, monkeypatch, scope):
    read = Mock()
    monkeypatch.setattr(status, "handle", read)
    for other, token in TOKENS.items():
        if other == scope:
            continue
        response = invoke(app, ROUTES[scope], key=token, body=b"{}",
                          method="GET" if scope in {"health", "status"} else "POST")
        assert response["status"] == 401
    read.assert_not_called()


@pytest.mark.parametrize("token", [None, *TOKENS.values(), "former-social-" + "x" * 40])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_discarded_social_route_never_connects(app, token, method):
    response = invoke(app, "/v1/social/queue", key=token or "", body=b"{}", method=method,
                      headers={"HTTP_AUTHORIZATION": ""} if token is None else None)
    assert response["status"] == 404
    status.psycopg.connect.assert_not_called()


def test_status_has_no_write_method_and_preserves_stopped_heartbeat(app, monkeypatch):
    read = Mock(return_value={"heartbeats": [{"sender": "Arian", "lastAlive": None, "runtimeMode": "email_only"}]})
    monkeypatch.setattr(status, "handle", read)
    assert invoke(app, ROUTES["status"], key=TOKENS["status"], body=b"{}")["status"] == 405
    read.assert_not_called()
    response = invoke(app, ROUTES["status"], key=TOKENS["status"], method="GET")
    assert response["status"] == 200 and json.loads(response["body"])["heartbeats"][0]["lastAlive"] is None
    read.assert_called_once_with("fake-status")


def test_status_errors_do_not_expose_secrets(app, monkeypatch):
    monkeypatch.setattr(status, "handle", Mock(side_effect=RuntimeError("password=private")))
    response = invoke(app, ROUTES["status"], key=TOKENS["status"], method="GET")
    assert response["status"] == 503 and b"private" not in response["body"]


def test_slack_only_installation_can_start_before_optional_status_scope():
    env = {"OUTREACH_GATEWAY_MODE": "origin", "DATABASE_URL": "postgresql://slack:fake@127.0.0.1/db",
           "SLACK_SIGNING_SECRET": "synthetic", "SLACK_BOT_TOKEN": "synthetic", "LLM_API_KEY": "synthetic", "AI_MODEL": "synthetic",
           KEYS["slack"]: TOKENS["slack"], KEYS["health"]: TOKENS["health"]}
    # Old candidate configuration cannot re-enable the discarded route or role.
    config = Config.from_env({**env, "OUTREACH_GATEWAY_SOCIAL_KEY": "old-" + "x" * 40,
                             "OUTREACH_GATEWAY_SOCIAL_DATABASE_URL": "postgresql://social:fake@127.0.0.1/db"})
    assert set(config.keys) == {"slack", "health"} and set(config.databases) == {"slack"}
    app = App(config, probe=lambda *_: None)
    try:
        assert invoke(app, "/v1/social/queue", key="old-" + "x" * 40, body=b"{}")["status"] == 404
        assert invoke(app, ROUTES["status"], key=TOKENS["status"], method="GET")["status"] == 404
    finally:
        app.close()
    with pytest.raises(ValueError):
        Config.from_env({**env, KEYS["status"]: TOKENS["status"]})
    with pytest.raises(ValueError):
        Config.from_env({**env, DATABASE_VARS["status"]: env["DATABASE_URL"]})
    with pytest.raises(ValueError, match="separate"):
        Config.from_env({**env, KEYS["status"]: TOKENS["status"], DATABASE_VARS["status"]: env["DATABASE_URL"]})
