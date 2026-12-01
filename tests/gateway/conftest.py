"""Optional real SQL suite: creates its OWN loopback-only PostgreSQL cluster."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys

import psycopg
from psycopg.conninfo import make_conninfo
import pytest
from dotenv import dotenv_values


@pytest.fixture(scope="session")
def local_postgres(tmp_path_factory):
    binary_dir = os.environ.get("GATEWAY_TEST_PG_BIN")
    if not binary_dir:
        pytest.skip("Set GATEWAY_TEST_PG_BIN for a NEW disposable PostgreSQL cluster")
    root = tmp_path_factory.mktemp("gateway-postgres")
    suffix = ".exe" if sys.platform == "win32" else ""
    def binary(name):
        path = Path(binary_dir) / (name + suffix)
        assert path.is_file()
        return str(path)
    def run(*args):
        # Windows postgres children can inherit PIPE handles from pg_ctl and
        # keep communicate() waiting. Dedicated files avoid that launcher race.
        with (root / "command.log").open("w+") as output:
            result = subprocess.run(args, stdout=output, stderr=output, timeout=45,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            output.seek(0)
            diagnostic = output.read()
        if result.returncode:
            pytest.fail("Disposable PostgreSQL command failed: " + diagnostic[-1800:])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    password = secrets.token_urlsafe(24)
    pwfile = root / "password"
    pwfile.write_text(password, encoding="utf8")
    data = root / "data"
    run(binary("initdb"), "-D", str(data), "-U", "gateway_test_admin", "--auth=scram-sha-256",
        "--pwfile=" + str(pwfile), "--encoding=UTF8", "--no-locale")
    options = f"-h 127.0.0.1 -p {port} -c shared_buffers=32MB -c max_connections=20 -c fsync=off"
    run(binary("pg_ctl"), "-D", str(data), "-l", str(root / "postgres.log"), "-o", options, "-w", "start")
    admin_url = make_conninfo(host="127.0.0.1", hostaddr="127.0.0.1", port=str(port), dbname="postgres",
                             user="gateway_test_admin", password=password)
    try:
        from outreach_gateway import prepare
        from outreach_gateway.permissions import SLACK_READ
        with psycopg.connect(admin_url, autocommit=True) as conn:
            for table in SLACK_READ:
                conn.execute(f'CREATE TABLE "{table}" (id bigserial PRIMARY KEY)')
            conn.execute("""CREATE TABLE linkedin_linkedinrepost (
                id bigserial PRIMARY KEY,external_ref varchar(100) UNIQUE NOT NULL,operator varchar(80) NOT NULL,
                post_url varchar(200) NOT NULL,commentary text NOT NULL,status varchar(20) NOT NULL,
                scheduled_for timestamptz,started_at timestamptz,completed_at timestamptz,click_attempted_at timestamptz,
                result_url varchar(200) NOT NULL,error_type varchar(80) NOT NULL,retry_count smallint NOT NULL DEFAULT 0,
                created_at timestamptz NOT NULL,updated_at timestamptz NOT NULL,
                CHECK(status IN ('queued','running','sent','failed','uncertain','skipped')),
                CHECK(status <> 'sent' OR result_url <> ''))""")
            conn.execute("""CREATE TABLE linkedin_linkedinpost (
                id bigserial PRIMARY KEY,external_ref varchar(100) UNIQUE NOT NULL,operator varchar(80) NOT NULL,
                commentary text NOT NULL DEFAULT '',media_kind varchar(20) NOT NULL DEFAULT '',media_url varchar(500) NOT NULL DEFAULT '',
                media_sha256 varchar(64) NOT NULL DEFAULT '',media_bytes integer,media_name varchar(200) NOT NULL DEFAULT '',
                document_title varchar(200) NOT NULL DEFAULT '',status varchar(20) NOT NULL DEFAULT 'queued',
                scheduled_for timestamptz,started_at timestamptz,completed_at timestamptz,click_attempted_at timestamptz,
                result_url varchar(200) NOT NULL DEFAULT '',error_type varchar(80) NOT NULL DEFAULT '',retry_count smallint NOT NULL DEFAULT 0,
                created_at timestamptz NOT NULL,updated_at timestamptz NOT NULL,
                CHECK(status IN ('queued','running','sent','failed','uncertain','skipped')),
                CHECK(status <> 'sent' OR result_url <> ''),CHECK(media_kind IN ('','image','document')),
                CHECK(commentary <> '' OR media_kind <> ''))""")
            conn.execute("CREATE TABLE linkedin_daemonheartbeat (id bigserial PRIMARY KEY,sender varchar(100) UNIQUE NOT NULL,last_alive timestamptz,runtime_mode varchar(16) NOT NULL,rb2b_coordination jsonb DEFAULT '{}')")
            identity = str(conn.execute("SELECT system_identifier FROM pg_control_system()").fetchone()[0])
        admin_env, provider_env = root / "admin.env", root / "provider.env"
        admin_env.write_text("DATABASE_URL=" + json.dumps(admin_url) + "\n")
        provider_env.write_text("".join(key + "=synthetic-test\n" for key in prepare.PROVIDER_KEYS))
        initial, extended = root / "initial.env", root / "extended.env"
        common = ["prepare", "--admin-env-file", str(admin_env), "--local-port", str(port), "--apply",
                  "--expected-system-id", identity, "--release", "synthetic-release"]
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sys, "argv", common + ["--provider-env-file", str(provider_env), "--output", str(initial)])
            prepare.main()
            old = dict(dotenv_values(initial, interpolate=False))
            patch.setattr(sys, "argv", common + ["--extend-env-file", str(initial), "--output", str(extended), "--integrations", "social", "status"])
            prepare.main()
        yield {"admin": admin_url, "env": dict(dotenv_values(extended, interpolate=False)), "initial": old,
               "initial_path": initial, "root": root}
    finally:
        run(binary("pg_ctl"), "-D", str(data), "-m", "fast", "-w", "stop")
