"""Prepare separate database roles and a private host configuration on the Mac.

Preview by default. Apply creates new roles only; it refuses to rotate or alter
an existing role, never changes workers, tables, campaigns, firewall or Tailscale.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets

from dotenv import dotenv_values
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from outreach_gateway.permissions import DATABASE_VARS, GRANTS, check_database, require_local_database
from outreach_gateway.relay import KEYS

ROLES = {name: "openoutreach_gateway_" + name for name in GRANTS}
PROVIDER_KEYS = ("SLACK_SIGNING_SECRET", "SLACK_BOT_TOKEN", "LLM_API_KEY", "AI_MODEL")


def apply_grants(conn, kind, password):
    role = sql.Identifier(ROLES[kind])
    conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE "
                         "NOREPLICATION NOBYPASSRLS PASSWORD {}").format(role, sql.Literal(password)))
    database = conn.execute("SELECT current_database()").fetchone()[0]
    conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(database), role))
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
    conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '8s'").format(role))
    conn.execute(sql.SQL("ALTER ROLE {} SET lock_timeout = '1s'").format(role))
    if kind == "status":
        conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role))
    reads, writes = GRANTS[kind]
    for table in reads:
        conn.execute(sql.SQL("GRANT SELECT ON TABLE {} TO {}").format(sql.Identifier("public", table), role))
    for table, privileges in writes.items():
        conn.execute(sql.SQL("GRANT {} ON TABLE {} TO {}").format(
            sql.SQL(", ").join(sql.SQL(p) for p in privileges), sql.Identifier("public", table), role))
        sequence = conn.execute("SELECT pg_get_serial_sequence(%s,'id')", ("public." + table,)).fetchone()[0]
        if sequence:
            conn.execute(sql.SQL("GRANT USAGE, SELECT ON SEQUENCE {} TO {}").format(
                sql.Identifier(*sequence.split(".")), role))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-env-file", type=Path, required=True)
    parser.add_argument("--provider-env-file", type=Path, help="Existing provider secrets; defaults to admin env file")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-system-id", help="Required for apply; identifies the reviewed PostgreSQL cluster")
    parser.add_argument("--local-port", type=int, default=5432)
    parser.add_argument("--release", default="unversioned")
    parser.add_argument("--integrations", nargs="+", choices=tuple(GRANTS), default=["slack"])
    parser.add_argument("--extend-env-file", type=Path, help="Preserve an existing gateway and add new scopes to a NEW output file")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    selected = list(dict.fromkeys(args.integrations))
    if not args.extend_env_file and "slack" not in selected:
        parser.error("A fresh installation requires Slack; use --extend-env-file to add scopes")
    if not args.apply:
        print(json.dumps({"apply": False, "new_roles": {name: ROLES[name] for name in selected},
                          "grants": {name: GRANTS[name] for name in selected},
                          "extends": str(args.extend_env_file) if args.extend_env_file else None,
                          "output": str(args.output), "changes_outreach_data": False}, indent=2))
        return
    if not args.expected_system_id:
        parser.error("--expected-system-id is required for apply")
    if args.output.exists():
        parser.error("Output already exists; preserve its credentials and inspect before retrying")
    admin = dotenv_values(args.admin_env_file, interpolate=False)
    from outreach_gateway.app import Config
    existing = {}
    if args.extend_env_file:
        existing = dict(dotenv_values(args.extend_env_file, interpolate=False))
        Config.from_env(existing)
        if any(existing.get(KEYS[name]) or existing.get(DATABASE_VARS[name]) for name in selected):
            parser.error("Selected scope is already configured; no credential rotation is performed")
    provider = existing or dotenv_values(args.provider_env_file or args.admin_env_file, interpolate=False)
    missing = [key for key in PROVIDER_KEYS if not provider.get(key)]
    if missing:
        parser.error("Missing provider configuration: " + ", ".join(missing))
    params = conninfo_to_dict(admin.get("DATABASE_URL") or "")
    params.update(host="127.0.0.1", hostaddr="127.0.0.1", port=str(args.local_port))
    params.pop("service", None)
    admin_url = make_conninfo(**params)
    require_local_database(admin_url)
    passwords = {name: secrets.token_urlsafe(48) for name in selected}
    env = {**existing, "OUTREACH_GATEWAY_MODE": "origin", "OUTREACH_GATEWAY_RELEASE": args.release,
           **{KEYS[name]: secrets.token_urlsafe(48) for name in selected},
           **{key: provider[key] for key in PROVIDER_KEYS}}
    env.setdefault(KEYS["health"], secrets.token_urlsafe(48))
    for optional in ("LLM_API_BASE",):
        if provider.get(optional):
            env[optional] = provider[optional]
    for name in selected:
        env[DATABASE_VARS[name]] = make_conninfo(
            **{**params, "user": ROLES[name], "password": passwords[name]})
    config = Config.from_env(env)
    with psycopg.connect(admin_url, connect_timeout=4, options="-c statement_timeout=5000 -c lock_timeout=1000") as conn:
        actual = str(conn.execute("SELECT system_identifier FROM pg_control_system()").fetchone()[0])
        if actual != args.expected_system_id:
            raise SystemExit("Cluster identity mismatch; no roles or files changed")
        existing_roles = conn.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)", ([ROLES[name] for name in selected],)).fetchall()
        if existing_roles:
            raise SystemExit("Gateway roles already exist; no automatic password rotation or permission changes")
        # Protect the credentials before any possible commit. A failed/uncertain
        # commit leaves this file available for recovery; never blindly rerun.
        args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write("".join(f"{name}={json.dumps(value)}\n" for name, value in env.items()))
            stream.flush()
            os.fsync(stream.fileno())
        for name in selected:
            apply_grants(conn, name, passwords[name])
    for name, url in config.databases.items():
        check_database(url, name)
    print("Created and verified restricted gateway roles. Private configuration: " + str(args.output))


if __name__ == "__main__":
    try:
        main()
    except psycopg.Error as exc:
        raise SystemExit(f"Gateway preparation failed ({type(exc).__name__}); inspect any private output before retrying.") from None
