from concurrent.futures import ThreadPoolExecutor
import json
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from outreach_gateway import social, status
from outreach_gateway.app import App, Config
from outreach_gateway.permissions import DATABASE_VARS, check_database
from outreach_gateway.relay import KEYS, ROUTES
from test_gateway import invoke
from test_consumers import task


def queued(kind="repost", **changes):
    return task(kind, externalRef="qa-" + uuid4().hex, **changes)


def test_initial_and_extension_preserve_slack_credentials(local_postgres):
    env = local_postgres["env"]
    for key in ("DATABASE_URL", KEYS["slack"], KEYS["health"], "SLACK_BOT_TOKEN"):
        assert env[key] == local_postgres["initial"][key]
    assert set(Config.from_env(env).databases) == {"slack", "social", "status"}
    for name, variable in DATABASE_VARS.items():
        check_database(env[variable], name)


@pytest.mark.parametrize("kind", ["repost", "post"])
def test_real_queue_idempotency_immutable_payload_and_cancel(local_postgres, kind):
    url = local_postgres["env"][DATABASE_VARS["social"]]
    payload = queued(kind)
    assert social.handle(url, payload) == {"status": "queued"}
    assert social.handle(url, {**payload, "scheduledFor": "2027-01-04T14:00:00Z"}) == {"status": "queued"}
    with pytest.raises(social.PayloadConflict):
        social.handle(url, {**payload, "commentary": "Changed copy"})
    with psycopg.connect(local_postgres["admin"]) as conn:
        rows = conn.execute(sql.SQL("SELECT commentary,scheduled_for FROM {} WHERE external_ref=%s").format(sql.Identifier(social.TABLES[kind])), (payload["externalRef"],)).fetchall()
    assert len(rows) == 1 and rows[0][0] == payload["commentary"] and rows[0][1].day == 4
    request = {"kind": kind, "operation": "cancel", "externalRef": payload["externalRef"]}
    assert social.handle(url, request) == {"status": "skipped"}
    assert social.handle(url, request) == {"status": "skipped"}
    assert social.handle(url, payload) == {"status": "skipped"}  # Never reopen a terminal row.
    readback = social.handle(url, {"kind": kind, "operation": "status", "externalRefs": [payload["externalRef"], "missing"]})
    assert len(readback["results"]) == 1 and readback["results"][0]["status"] == "skipped"


@pytest.mark.parametrize("kind", ["repost", "post"])
@pytest.mark.parametrize("state", ["running", "sent", "failed", "uncertain"])
def test_worker_owned_and_terminal_rows_cannot_be_rescheduled_or_cancelled(local_postgres, kind, state):
    url = local_postgres["env"][DATABASE_VARS["social"]]
    payload = queued(kind)
    social.handle(url, payload)
    with psycopg.connect(local_postgres["admin"]) as conn:
        conn.execute(sql.SQL("UPDATE {} SET status=%s,result_url='https://www.linkedin.com/feed/update/urn:li:activity:1/' WHERE external_ref=%s").format(sql.Identifier(social.TABLES[kind])), (state, payload["externalRef"]))
    assert social.handle(url, {**payload, "scheduledFor": "2028-01-01T12:00:00Z"}) == {"status": state}
    assert social.handle(url, {"kind": kind, "operation": "cancel", "externalRef": payload["externalRef"]}) == {"status": state}
    with psycopg.connect(local_postgres["admin"]) as conn:
        assert conn.execute(sql.SQL("SELECT scheduled_for FROM {} WHERE external_ref=%s").format(sql.Identifier(social.TABLES[kind])), (payload["externalRef"],)).fetchone()[0].year == 2027


def test_concurrent_duplicate_delivery_creates_one_row(local_postgres):
    url = local_postgres["env"][DATABASE_VARS["social"]]
    payload = queued()
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: social.handle(url, payload), range(4))) == [{"status": "queued"}] * 4
    with psycopg.connect(local_postgres["admin"]) as conn:
        assert conn.execute("SELECT count(*) FROM linkedin_linkedinrepost WHERE external_ref=%s", (payload["externalRef"],)).fetchone() == (1,)


def test_status_only_reads_email_heartbeats_and_never_fabricates_freshness(local_postgres):
    with psycopg.connect(local_postgres["admin"]) as conn:
        conn.execute("INSERT INTO linkedin_daemonheartbeat(sender,last_alive,runtime_mode) VALUES ('email-active','2026-01-01T00:00:00Z','email_only'),('email-stopped',NULL,'email_only'),('linkedin-active',now(),'linkedin')")
    rows = status.handle(local_postgres["env"][DATABASE_VARS["status"]])["heartbeats"]
    assert rows == [{"sender": "email-active", "lastAlive": "2026-01-01T00:00:00Z", "runtimeMode": "email_only"},
                    {"sender": "email-stopped", "lastAlive": None, "runtimeMode": "email_only"}]


@pytest.mark.parametrize("scope,query", [("social", "INSERT INTO linkedin_campaign DEFAULT VALUES"),
    ("social", "SELECT * FROM crm_lead"), ("social", "DELETE FROM linkedin_linkedinpost"),
    ("status", "SELECT * FROM linkedin_linkedinpost"), ("status", "UPDATE linkedin_daemonheartbeat SET last_alive=now()"),
    ("slack", "INSERT INTO linkedin_linkedinpost DEFAULT VALUES")])
def test_database_roles_deny_other_capabilities(local_postgres, scope, query):
    with psycopg.connect(local_postgres["env"][DATABASE_VARS[scope]]) as conn:
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction)):
            conn.execute(query)


def test_scoped_http_dispatch_to_real_postgres(local_postgres):
    env = local_postgres["env"]
    app = App(Config.from_env(env))
    try:
        response = invoke(app, ROUTES["social"], key=env[KEYS["social"]], body=json.dumps(queued("post")).encode())
        assert response["status"] == 200 and json.loads(response["body"]) == {"status": "queued"}
        response = invoke(app, ROUTES["health"], key=env[KEYS["health"]], method="GET")
        assert response["status"] == 200 and json.loads(response["body"])["checked"] == ["slack", "social", "status"]
    finally:
        app.close()
