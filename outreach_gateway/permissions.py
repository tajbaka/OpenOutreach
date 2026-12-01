"""Explicit database grants for HTTP integrations, never the sending workers."""
import psycopg
from psycopg.conninfo import conninfo_to_dict

SLACK_READ = (
    "auth_user", "crm_lead", "crm_deal", "crm_message", "crm_salesowner",
    "linkedin_campaign", "linkedin_campaignmessageenrollment", "linkedin_messageprogramversion",
    "linkedin_outbounddelivery", "linkedin_linkedinfeedpost", "linkedin_linkedinfeedobservation",
    "linkedin_task", "linkedin_slackleadcontextartifact", "linkedin_slackreplydraftjob",
    "linkedin_linkedinfeedcomment",
)
SLACK_WRITE = {
    "linkedin_task": ("INSERT", "DELETE"),
    "linkedin_slackleadcontextartifact": ("INSERT", "UPDATE"),
    "linkedin_slackreplydraftjob": ("INSERT", "UPDATE"),
    "linkedin_linkedinfeedcomment": ("INSERT", "UPDATE"),
}
SOCIAL_READ = ("linkedin_linkedinrepost", "linkedin_linkedinpost")
SOCIAL_WRITE = {table: ("INSERT", "UPDATE") for table in SOCIAL_READ}
GRANTS = {"slack": (SLACK_READ, SLACK_WRITE), "social": (SOCIAL_READ, SOCIAL_WRITE),
          "status": (("linkedin_daemonheartbeat",), {})}
DATABASE_VARS = {"slack": "DATABASE_URL", "social": "OUTREACH_GATEWAY_SOCIAL_DATABASE_URL",
                 "status": "OUTREACH_GATEWAY_STATUS_DATABASE_URL"}


def require_local_database(url):
    config = conninfo_to_dict(url)
    # Use a local Docker port or Unix socket. No inherited libpq host/service.
    if config.get("service") or not config.get("user") or not config.get("dbname"):
        raise ValueError("Explicit local database, name and role are required")
    for value in (config.get("host", ""), config.get("hostaddr", "127.0.0.1")):
        if value not in {"127.0.0.1", "::1", "localhost"} and not value.startswith("/"):
            raise ValueError("Gateway database must be on this host")
    return config


def check_database(url, kind):
    require_local_database(url)
    with psycopg.connect(url, connect_timeout=3,
                         options="-c default_transaction_read_only=on -c statement_timeout=2000 -c lock_timeout=1000") as conn:
        row = conn.execute(
            "SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls "
            "FROM pg_roles WHERE rolname=current_user"
        ).fetchone()
        if row is None or any(row):
            raise ValueError("Gateway database role is privileged")
        # Membership could allow SET ROLE into a privileged or broader role.
        if conn.execute("SELECT EXISTS(SELECT 1 FROM pg_auth_members "
                        "WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user))").fetchone()[0]:
            raise ValueError("Gateway role must not inherit other roles")
        reads, writes = GRANTS[kind]
        for table, in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' "
            "AND has_table_privilege(current_user,quote_ident(schemaname)||'.'||quote_ident(tablename),'SELECT')"
        ).fetchall():
            if table not in reads:
                raise ValueError("Gateway has an unexpected read grant")
        for table in reads:
            if not conn.execute("SELECT has_table_privilege(current_user,%s,'SELECT')", (table,)).fetchone()[0]:
                raise ValueError("Missing gateway read grant")
        for table, privileges in writes.items():
            for privilege in privileges:
                if not conn.execute("SELECT has_table_privilege(current_user,%s,%s)", (table, privilege)).fetchone()[0]:
                    raise ValueError("Missing gateway write grant")
            sequence = conn.execute("SELECT pg_get_serial_sequence(%s,'id')", (table,)).fetchone()[0]
            if sequence and not conn.execute("SELECT has_sequence_privilege(current_user,%s,'USAGE')", (sequence,)).fetchone()[0]:
                raise ValueError("Missing gateway sequence grant")
        # No gateway role may create campaigns or write unrelated user tables.
        for table, privilege in conn.execute(
            "SELECT quote_ident(schemaname)||'.'||quote_ident(tablename),p "
            "FROM pg_tables CROSS JOIN unnest(ARRAY['INSERT','UPDATE','DELETE','TRUNCATE','TRIGGER']) p "
            "WHERE schemaname='public' AND has_table_privilege(current_user,"
            "quote_ident(schemaname)||'.'||quote_ident(tablename),p)"
        ).fetchall():
            if privilege not in writes.get(table.removeprefix("public."), ()):
                raise ValueError("Gateway has an unexpected write grant")
        if conn.execute("SELECT has_schema_privilege(current_user,'public','CREATE')").fetchone()[0]:
            raise ValueError("Gateway role can create schema objects")
        if conn.execute("SELECT has_database_privilege(current_user,current_database(),'CREATE')").fetchone()[0]:
            raise ValueError("Gateway role can create schemas")
        conn.execute("SELECT 1").fetchone()
