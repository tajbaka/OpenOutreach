"""Read only the existing email-runtime heartbeat signal, never outreach data."""
from datetime import timezone

import psycopg
from psycopg.rows import dict_row


def iso(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if value else None


def handle(url):
    with psycopg.connect(url, connect_timeout=3,
                         options="-c default_transaction_read_only=on -c statement_timeout=2000 -c lock_timeout=1000",
                         row_factory=dict_row) as conn:
        rows = conn.execute("SELECT sender,last_alive,runtime_mode FROM linkedin_daemonheartbeat "
                            "WHERE runtime_mode='email_only' ORDER BY sender LIMIT 501").fetchall()
        if len(rows) > 500:
            raise ValueError("heartbeat_limit_exceeded")
        return {"heartbeats": [{"sender": r["sender"], "lastAlive": iso(r["last_alive"]), "runtimeMode": r["runtime_mode"]} for r in rows]}
