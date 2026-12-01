import json

import psycopg
import pytest

from outreach_gateway import status
from outreach_gateway.app import App, Config
from outreach_gateway.permissions import DATABASE_VARS, check_database
from outreach_gateway.relay import KEYS, ROUTES
from test_gateway import invoke


def test_initial_and_extension_preserve_slack_credentials(local_postgres):
    env = local_postgres["env"]
    for key in ("DATABASE_URL", KEYS["slack"], KEYS["health"], "SLACK_BOT_TOKEN"):
        assert env[key] == local_postgres["initial"][key]
    assert set(Config.from_env(env).databases) == {"slack", "status"}
    for name, variable in DATABASE_VARS.items():
        check_database(env[variable], name)
    with psycopg.connect(local_postgres["admin"]) as conn:
        assert conn.execute("SELECT count(*) FROM pg_roles WHERE rolname='openoutreach_gateway_social'").fetchone() == (0,)


def test_status_only_reads_email_heartbeats_and_never_fabricates_freshness(local_postgres):
    with psycopg.connect(local_postgres["admin"]) as conn:
        conn.execute("INSERT INTO linkedin_daemonheartbeat(sender,last_alive,runtime_mode) VALUES ('email-active','2026-01-01T00:00:00Z','email_only'),('email-stopped',NULL,'email_only'),('linkedin-active',now(),'linkedin')")
    rows = status.handle(local_postgres["env"][DATABASE_VARS["status"]])["heartbeats"]
    assert rows == [{"sender": "email-active", "lastAlive": "2026-01-01T00:00:00Z", "runtimeMode": "email_only"},
                    {"sender": "email-stopped", "lastAlive": None, "runtimeMode": "email_only"}]


@pytest.mark.parametrize("scope,query", [("slack", "INSERT INTO linkedin_campaign DEFAULT VALUES"),
    ("status", "SELECT * FROM crm_lead"), ("status", "SELECT * FROM linkedin_linkedinpost"),
    ("status", "UPDATE linkedin_daemonheartbeat SET last_alive=now()"),
    ("slack", "INSERT INTO linkedin_linkedinpost DEFAULT VALUES"),
    ("slack", "INSERT INTO linkedin_linkedinrepost DEFAULT VALUES")])
def test_database_roles_deny_other_capabilities(local_postgres, scope, query):
    with psycopg.connect(local_postgres["env"][DATABASE_VARS[scope]]) as conn:
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction)):
            conn.execute(query)


def test_scoped_http_dispatch_to_real_postgres(local_postgres):
    env = local_postgres["env"]
    app = App(Config.from_env(env))
    try:
        response = invoke(app, ROUTES["status"], key=env[KEYS["status"]], method="GET")
        assert response["status"] == 200 and isinstance(json.loads(response["body"])["heartbeats"], list)
        response = invoke(app, ROUTES["health"], key=env[KEYS["health"]], method="GET")
        assert response["status"] == 200 and json.loads(response["body"])["checked"] == ["slack", "status"]
        assert invoke(app, "/v1/social/queue", key=env[KEYS["slack"]], body=b"{}")["status"] == 404
    finally:
        app.close()
