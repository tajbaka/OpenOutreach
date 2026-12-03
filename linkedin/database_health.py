"""Independent, bounded, read-only SQL health checks; never worker operations."""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from dotenv import dotenv_values


def probe_database() -> dict:
    """Check the checkout's actual endpoint without sharing an ORM connection.

    Only categorical results leave this function. In particular, libpq errors
    can contain credentials/hosts and must never be serialized.
    """
    started = time.monotonic()
    url = os.environ.get("DATABASE_URL")
    if url is None:
        url = dotenv_values(Path(__file__).resolve().parents[1] / ".env").get("DATABASE_URL")
    result = {"checked_at": datetime.now(timezone.utc).isoformat(), "outcome": "failed"}
    if not url:
        return {**result, "reason": "not_configured", "latency_ms": 0}
    try:
        with psycopg.connect(
            url, autocommit=True, connect_timeout=5,
            keepalives=1, keepalives_idle=5, keepalives_interval=5,
            keepalives_count=2, tcp_user_timeout=5000,
            options="-c default_transaction_read_only=on -c statement_timeout=5000 -c lock_timeout=1000 -c application_name=openoutreach_database_health",
        ) as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT 1")
                if cursor.fetchone() != (1,):
                    raise RuntimeError("Unexpected database health result")
        result.update(outcome="success", reason="sql_verified")
    except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
        code = getattr(exc, "sqlstate", None) or ""
        reason = "authentication_failed" if code.startswith("28") else "connection_unavailable"
        if isinstance(exc, psycopg.errors.ConnectionTimeout):
            reason = "connection_timeout"
        result.update(reason=reason)
    result["latency_ms"] = round((time.monotonic() - started) * 1000)
    return result


def wait_for_database(*, probe, stopped, on_wait, on_recovered, interval=30):
    """Require three spaced successes before replacing an exited worker.

    Healthy children keep running; only the caller's launch is held. Failed
    samples reset the streak. The independent emergency watchdog can interrupt
    the wait immediately, and no Task or uncertain send is retried here.
    """
    streak = 0
    announced = False
    while not stopped.is_set():
        result = probe()
        if stopped.is_set():
            return False
        if result["outcome"] == "success":
            streak += 1
            if streak >= 3:
                if announced:
                    on_recovered()
                return True
        else:
            streak = 0
            if not announced:
                on_wait()
                announced = True
        if stopped.wait(interval):
            return False
    return False
