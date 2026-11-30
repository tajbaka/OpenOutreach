"""Raw SQL storage for bounce scans and notices. Takes an open psycopg connection, never commits."""

from datetime import date, datetime, timedelta, timezone

from psycopg.rows import dict_row

from campaign_dashboard.bounce_parser import ParsedBounce
from campaign_dashboard.config import (
    BACKFILL_START,
    MAILBOXES,
    MATCH_TOLERANCE_MINUTES,
    REFRESH_COOLDOWN_SECONDS,
    RESCAN_OVERLAP_DAYS,
    SCAN_STALE_SECONDS,
)

_NOTICES = "email_bounces_bouncenotice"
_SCANS = "email_bounces_bouncescan"


def _cursor(conn):
    return conn.cursor(row_factory=dict_row)


def tables_ready(conn) -> bool:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT to_regclass(%s) IS NOT NULL AND to_regclass(%s) IS NOT NULL AS ready",
            (_NOTICES, _SCANS),
        )
        return bool(cur.fetchone()["ready"])


def begin_scan(conn, mailbox: str, trigger: str, now: datetime) -> tuple[int | None, str]:
    with _cursor(conn) as cur:
        cur.execute(
            f"UPDATE {_SCANS} SET finished_at = %s, error = 'abandoned' "
            "WHERE mailbox = %s AND finished_at IS NULL AND started_at < %s",
            (now, mailbox, now - timedelta(seconds=SCAN_STALE_SECONDS)),
        )
        if trigger == "button":
            cur.execute(
                f"SELECT 1 FROM {_SCANS} WHERE mailbox = %s AND finished_at IS NULL", (mailbox,)
            )
            if cur.fetchone():
                return None, "running"
            cur.execute(
                f"SELECT 1 FROM {_SCANS} WHERE mailbox = %s AND started_at > %s",
                (mailbox, now - timedelta(seconds=REFRESH_COOLDOWN_SECONDS)),
            )
            if cur.fetchone():
                return None, "cooldown"
        cur.execute(
            f"INSERT INTO {_SCANS} (mailbox, triggered_by, started_at) VALUES (%s, %s, %s) "
            "ON CONFLICT (mailbox) WHERE finished_at IS NULL DO NOTHING RETURNING id",
            (mailbox, trigger, now),
        )
        row = cur.fetchone()
    if row is None:
        return None, "running"
    return row["id"], ""


def finish_scan(
    conn,
    scan_id: int,
    *,
    now: datetime,
    listed: int,
    fetched: int,
    stored: int,
    matched: int,
    skipped: int,
    error: str = "",
) -> None:
    with _cursor(conn) as cur:
        cur.execute(
            f"UPDATE {_SCANS} SET finished_at = %s, listed = %s, fetched = %s, stored = %s, "
            "matched = %s, skipped = %s, error = %s WHERE id = %s",
            (now, listed, fetched, stored, matched, skipped, error[:200], scan_id),
        )


def scan_window_start(conn, mailbox: str) -> date:
    with _cursor(conn) as cur:
        cur.execute(
            f"SELECT started_at FROM {_SCANS} WHERE mailbox = %s AND finished_at IS NOT NULL "
            "AND error = '' ORDER BY started_at DESC LIMIT 1",
            (mailbox,),
        )
        row = cur.fetchone()
    if row is None:
        return BACKFILL_START
    return row["started_at"].astimezone(timezone.utc).date() - timedelta(days=RESCAN_OVERLAP_DAYS)


def known_message_ids(conn, mailbox: str, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    with _cursor(conn) as cur:
        cur.execute(
            f"SELECT gmail_message_id FROM {_NOTICES} "
            "WHERE mailbox = %s AND gmail_message_id = ANY(%s)",
            (mailbox, list(ids)),
        )
        return {row["gmail_message_id"] for row in cur.fetchall()}


# Column widths of email_bounces_bouncenotice, applied again here as a second line of defence.
_NOTICE_WIDTHS = {
    "mailbox": 32,
    "gmail_message_id": 64,
    "gmail_thread_id": 64,
    "recipient": 320,
    "kind": 8,
    "status_code": 16,
    "reason": 24,
    "diagnostic": 300,
    "original_message_id": 998,
    "original_subject": 300,
}


def insert_notice(
    conn,
    mailbox: str,
    gmail_message_id: str,
    gmail_thread_id: str,
    received_at: datetime,
    parsed: ParsedBounce,
) -> bool:
    values = {
        "mailbox": mailbox,
        "gmail_message_id": gmail_message_id,
        "gmail_thread_id": gmail_thread_id,
        "recipient": parsed.recipient,
        "kind": parsed.kind,
        "status_code": parsed.status_code,
        "reason": parsed.reason,
        "diagnostic": parsed.diagnostic,
        "original_message_id": parsed.original_message_id,
        "original_subject": parsed.original_subject,
    }
    fit = {name: (value or "")[: _NOTICE_WIDTHS[name]] for name, value in values.items()}
    with _cursor(conn) as cur:
        cur.execute(
            f"INSERT INTO {_NOTICES} (mailbox, gmail_message_id, gmail_thread_id, received_at, "
            "recipient, kind, status_code, reason, diagnostic, original_message_id, original_subject) "
            "VALUES (%(mailbox)s, %(gmail_message_id)s, %(gmail_thread_id)s, %(received_at)s, "
            "%(recipient)s, %(kind)s, %(status_code)s, %(reason)s, %(diagnostic)s, "
            "%(original_message_id)s, %(original_subject)s) "
            "ON CONFLICT (mailbox, gmail_message_id) DO NOTHING RETURNING id",
            {**fit, "received_at": received_at},
        )
        return cur.fetchone() is not None


_LATEST_DELIVERY = """
    SELECT d.id AS delivery_id, deal.campaign_id AS campaign_id, deal.lead_id AS lead_id
    FROM linkedin_outbounddelivery d
    JOIN linkedin_campaignmessageenrollment e ON e.id = d.enrollment_id
    JOIN crm_deal deal ON deal.id = e.deal_id
    WHERE d.channel = 'gmail' AND d.status = 'sent'
      AND d.operator = ANY(%s) AND d.sent_at <= %s AND deal.lead_id = ANY(%s)
    ORDER BY d.sent_at DESC, d.id DESC LIMIT 1
"""


def _match_one(cur, mailbox: str, notice: dict) -> dict | None:
    """Return the link fields for one notice, or None when nothing matches."""
    operators = list(MAILBOXES[mailbox].operators)
    horizon = notice["received_at"] + timedelta(minutes=MATCH_TOLERANCE_MINUTES)
    prefix = f"{mailbox}:"

    # Rule 1: the bounced message's own RFC Message-ID.
    if notice["original_message_id"]:
        cur.execute(
            """
            SELECT m.id AS message_id, m.lead_id AS lead_id,
                   d.id AS delivery_id, deal.campaign_id AS campaign_id
            FROM crm_message m
            LEFT JOIN (
                linkedin_outbounddelivery d
                JOIN linkedin_campaignmessageenrollment e ON e.id = d.enrollment_id
                JOIN crm_deal deal ON deal.id = e.deal_id
            ) ON d.id::text = m.raw->>'delivery_id'
              AND d.channel = 'gmail'
              AND d.enrollment_id::text = m.raw->>'enrollment_id'
              AND deal.lead_id = m.lead_id
            WHERE m.source = 'gmail' AND m.direction = 'outbound'
              AND starts_with(m.external_id, %s)
              AND btrim(m.raw->>'rfc_message_id', '<> ') = %s
            ORDER BY m.sent_at DESC, m.id DESC LIMIT 1
            """,
            (prefix, notice["original_message_id"]),
        )
        hit = cur.fetchone()
        if hit:
            return {**hit, "match_rule": "message_id"}

    # Rule 2: the same Gmail thread, to a Lead with the bounced address.
    if notice["gmail_thread_id"]:
        cur.execute(
            """
            SELECT DISTINCT m.lead_id AS lead_id
            FROM crm_message m JOIN crm_lead l ON l.id = m.lead_id
            WHERE m.source = 'gmail' AND m.direction = 'outbound'
              AND m.thread_external_id = %s AND lower(l.email) = %s
            """,
            (prefix + notice["gmail_thread_id"], notice["recipient"].lower()),
        )
        thread_leads = [row["lead_id"] for row in cur.fetchall()]
        if thread_leads:
            cur.execute(_LATEST_DELIVERY, (operators, horizon, thread_leads))
            hit = cur.fetchone()
            if hit:
                cur.execute(
                    "SELECT id FROM crm_message WHERE source = 'gmail' AND direction = 'outbound' "
                    "AND thread_external_id = %s AND lead_id = %s AND raw->>'delivery_id' = %s "
                    "AND raw->>'enrollment_id' = (SELECT enrollment_id::text "
                    "FROM linkedin_outbounddelivery WHERE id = %s) "
                    "ORDER BY sent_at DESC, id DESC LIMIT 1",
                    (
                        prefix + notice["gmail_thread_id"],
                        hit["lead_id"],
                        str(hit["delivery_id"]),
                        hit["delivery_id"],
                    ),
                )
                message = cur.fetchone()
                return {**hit, "message_id": message["id"] if message else None, "match_rule": "thread"}

    # Rule 3 and 4: any Lead with the bounced address.
    cur.execute("SELECT id FROM crm_lead WHERE lower(email) = %s", (notice["recipient"].lower(),))
    leads = [row["id"] for row in cur.fetchall()]
    if not leads:
        return None
    cur.execute(_LATEST_DELIVERY, (operators, horizon, leads))
    hit = cur.fetchone()
    if hit:
        return {**hit, "message_id": None, "match_rule": "recipient"}
    if len(leads) == 1:
        return {
            "lead_id": leads[0],
            "delivery_id": None,
            "campaign_id": None,
            "message_id": None,
            "match_rule": "lead_only",
        }
    return None


def match_unmatched(conn, mailbox: str) -> int:
    changed = 0
    with _cursor(conn) as cur:
        cur.execute(
            f"SELECT id, recipient, gmail_thread_id, received_at, original_message_id, match_rule "
            f"FROM {_NOTICES} WHERE mailbox = %s AND delivery_id IS NULL ORDER BY id",
            (mailbox,),
        )
        notices = cur.fetchall()
        for notice in notices:
            link = _match_one(cur, mailbox, notice)
            if link is None:
                continue
            if link["match_rule"] == notice["match_rule"] and link["delivery_id"] is None:
                continue
            cur.execute(
                f"UPDATE {_NOTICES} SET lead_id = %s, delivery_id = %s, message_id = %s, "
                "campaign_id = %s, match_rule = %s WHERE id = %s",
                (
                    link["lead_id"],
                    link["delivery_id"],
                    link["message_id"],
                    link["campaign_id"],
                    link["match_rule"],
                    notice["id"],
                ),
            )
            changed += 1
    return changed


def last_scans(conn) -> dict[str, dict]:
    with _cursor(conn) as cur:
        cur.execute(
            f"SELECT DISTINCT ON (mailbox) mailbox, started_at, finished_at, error, stored, triggered_by "
            f"FROM {_SCANS} ORDER BY mailbox, started_at DESC, id DESC"
        )
        return {
            row["mailbox"]: {
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
                "error": row["error"],
                "stored": row["stored"],
                "triggered_by": row["triggered_by"],
            }
            for row in cur.fetchall()
        }
