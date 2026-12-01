"""Everything the board page needs for one filter state. Raw SQL, never commits, no Django.

Every count is a number of people (a person in two campaigns counts once in each), not
of notices or messages. A bounce notice without a campaign link is never counted.

Funnels, rates, the campaign table, the breakdowns and the bounce lists are cohorts:
LinkedIn people whose invitation was sent in the range, email people whose email stage
started in the range (the earliest address-lookup Task or Gmail delivery), each followed
to later steps whenever those happened. The charts over time count events on the
Toronto day (or Monday-started week) they happened.

`build_board` always runs QUERY_COUNT statements, however many campaigns match: per-deal
facts come back in one query and are aggregated here, and the per-step query receives
the cohort as arrays.
"""

import dataclasses
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from psycopg.rows import dict_row
from zoneinfo import ZoneInfo

from campaign_dashboard import store
from linkedin.operators import resolve_operator

TIMEZONE_NAME = "America/Toronto"
TIMEZONE = ZoneInfo(TIMEZONE_NAME)
RANGES = ("7d", "30d", "90d", "month", "all")
SENDERS = ("all", "Arian", "Eddy", "Athena", "Leili")
STATUSES = ("all", "active", "disabled", "finished")
BOUNCED_LIMIT = 200
QUERY_COUNT = 7
SERIES = ("invites", "acceptances", "emails_sent", "linkedin_replies", "email_replies", "hard_bounces")
_RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90}
_MAX_CAMPAIGN_ID = 999_999_999
_MAX_ICP_LENGTH = 160
_CHANNEL_ORDER = {"linkedin_connect": 0, "linkedin_followup": 1, "gmail": 2}

_DEAL = "crm_deal"
_ENROLL = "linkedin_campaignmessageenrollment"
_DELIVERY = "linkedin_outbounddelivery"
_NOTICE = "email_bounces_bouncenotice"


@dataclasses.dataclass(frozen=True)
class BoardFilters:
    date_range: str = "30d"
    sender: str = "all"
    status: str = "all"
    campaign: int | None = None
    icp: str | None = None

    def __post_init__(self):
        if self.date_range not in RANGES:
            raise ValueError("unknown date range")
        if self.sender not in SENDERS:
            raise ValueError("unknown sender")
        if self.status not in STATUSES:
            raise ValueError("unknown status")
        if self.campaign is not None and (
            type(self.campaign) is not int or not 1 <= self.campaign <= _MAX_CAMPAIGN_ID
        ):
            raise ValueError("bad campaign id")
        if self.icp is not None and (
            not isinstance(self.icp, str) or not 1 <= len(self.icp) <= _MAX_ICP_LENGTH or not self.icp.isprintable()
        ):
            raise ValueError("bad audience key")

    @classmethod
    def from_query(cls, query: dict[str, list[str]]) -> "BoardFilters":
        def first(key: str) -> str:
            values = query.get(key) or [""]
            return values[0]

        raw_campaign = first("campaign")
        campaign = None
        if raw_campaign:
            if not (raw_campaign.isascii() and raw_campaign.isdigit() and len(raw_campaign) <= 9):
                raise ValueError("bad campaign id")
            campaign = int(raw_campaign)
        return cls(
            date_range=first("range") or "30d",
            sender=first("sender") or "all",
            status=first("status") or "all",
            campaign=campaign,
            icp=first("icp") or None,
        )


def pct(part: int, whole: int) -> float | None:
    if not whole:
        return None
    return round(100 * part / whole, 1)


def _stat(count: int, n: int) -> dict:
    return {"count": count, "n": n, "rate": pct(count, n)}


def _sender_label(username: str | None) -> str:
    handle = resolve_operator(username)
    return "Eddy" if handle == "Chuka" else handle


def _rows(conn, sql: str, params: dict) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _iso(value):
    return value.isoformat() if isinstance(value, (datetime, date)) else value


def _local_day(ts: datetime) -> date:
    return ts.astimezone(TIMEZONE).date()


def _within(ts: datetime | None, lo: datetime | None, hi: datetime | None) -> bool:
    return ts is not None and (lo is None or ts >= lo) and (hi is None or ts < hi)


def _window(date_range: str, now: datetime) -> tuple[datetime | None, datetime | None]:
    """The range start (local midnight) and the start of the previous period of the same length."""
    if date_range == "all":
        return None, None
    today = _local_day(now)
    if date_range == "month":
        first_day = today.replace(day=1)
    else:
        first_day = today - timedelta(days=_RANGE_DAYS[date_range] - 1)
    start = datetime.combine(first_day, time(), TIMEZONE)
    return start, start - (now - start)


# --- queries -----------------------------------------------------------------------

_CAMPAIGNS_SQL = f"""
    SELECT c.id, c.name, c.status, u.username,
           (c.active_message_version_id IS NOT NULL OR EXISTS (
               SELECT 1 FROM {_ENROLL} e JOIN {_DEAL} d ON d.id = e.deal_id
                WHERE d.campaign_id = c.id)) AS bound
      FROM linkedin_campaign c
      LEFT JOIN auth_user u ON u.id = c.user_id
     WHERE (%(status)s = 'all' OR c.status = %(status)s)
     ORDER BY c.id DESC
"""

_ICP_OPTIONS_SQL = f"""
    SELECT DISTINCT e.audience_key AS icp
      FROM {_ENROLL} e JOIN {_DEAL} d ON d.id = e.deal_id
     WHERE d.campaign_id = ANY(%(ids)s)
     ORDER BY 1
"""

# One row per deal with anything on or after %(since)s. The LinkedIn reply is the first
# inbound LinkedIn message after the invitation of an accepted person; the email reply is
# the first inbound Gmail message after the first email; the hard bounce is the first
# permanent-failure notice linked to this campaign and Lead (emailed people only).
_FACTS_SQL = f"""
    WITH lookups AS (
        SELECT t.payload->>'deal_id' AS deal_key, min(t.created_at) AS first_at
          FROM linkedin_task t
         WHERE t.task_type = 'enrich_email'
         GROUP BY 1
    ),
    gmail AS (
        SELECT o.enrollment_id, min(o.created_at) AS first_created,
               min(o.sent_at) FILTER (WHERE o.status = 'sent') AS first_sent
          FROM {_DELIVERY} o
         WHERE o.channel = 'gmail'
         GROUP BY o.enrollment_id
    ),
    base AS (
        SELECT d.id, d.campaign_id, d.lead_id, e.audience_key AS icp,
               d.invitation_sent_at AS invited_at, d.connected_at,
               COALESCE(l.email, '') <> '' AS has_email,
               CASE WHEN jsonb_typeof(l.email_providers_tried) = 'array'
                    THEN jsonb_array_length(l.email_providers_tried) ELSE 0 END > 0 AS tried,
               LEAST(lk.first_at, g.first_created) AS email_start,
               g.first_sent
          FROM {_DEAL} d
          JOIN crm_lead l ON l.id = d.lead_id
          LEFT JOIN {_ENROLL} e ON e.deal_id = d.id
          LEFT JOIN lookups lk ON lk.deal_key = d.id::text
          LEFT JOIN gmail g ON g.enrollment_id = e.id
         WHERE d.campaign_id = ANY(%(ids)s)
           AND (%(icp)s::text IS NULL OR e.audience_key = %(icp)s::text)
           AND (d.invitation_sent_at IS NOT NULL OR lk.first_at IS NOT NULL OR g.first_created IS NOT NULL)
    ),
    facts AS (
        SELECT b.*,
               CASE WHEN b.invited_at IS NOT NULL AND b.connected_at IS NOT NULL THEN (
                   SELECT min(m.sent_at) FROM crm_message m
                    WHERE m.lead_id = b.lead_id AND m.source = 'linkedin' AND m.direction = 'inbound'
                      AND m.sent_at > b.invited_at) END AS linkedin_reply_at,
               CASE WHEN b.first_sent IS NOT NULL THEN (
                   SELECT min(m.sent_at) FROM crm_message m
                    WHERE m.lead_id = b.lead_id AND m.source = 'gmail' AND m.direction = 'inbound'
                      AND m.sent_at > b.first_sent) END AS email_reply_at,
               h.received_at AS hard_at, h.reason AS hard_reason
          FROM base b
          LEFT JOIN LATERAL (
              SELECT n.received_at, n.reason FROM {_NOTICE} n
               WHERE n.campaign_id = b.campaign_id AND n.lead_id = b.lead_id AND n.kind = 'hard'
               ORDER BY n.received_at, n.id LIMIT 1
          ) h ON b.first_sent IS NOT NULL
    )
    SELECT id, campaign_id, icp, invited_at, connected_at, has_email, tried, email_start, first_sent,
           linkedin_reply_at, email_reply_at, hard_at, hard_reason
      FROM facts
     WHERE %(since)s::timestamptz IS NULL
        OR GREATEST(invited_at, connected_at, linkedin_reply_at, email_start, email_reply_at, hard_at)
           >= %(since)s::timestamptz
"""

_EMAILS_SENT_SQL = f"""
    SELECT (o.sent_at AT TIME ZONE %(tz)s)::date AS day, count(*) AS sent
      FROM {_DELIVERY} o
      JOIN {_ENROLL} e ON e.id = o.enrollment_id
      JOIN {_DEAL} d ON d.id = e.deal_id
     WHERE d.campaign_id = ANY(%(ids)s)
       AND (%(icp)s::text IS NULL OR e.audience_key = %(icp)s::text)
       AND o.channel = 'gmail' AND o.status = 'sent'
       AND (%(start)s::timestamptz IS NULL OR o.sent_at >= %(start)s::timestamptz)
     GROUP BY 1
"""

# Sent deliveries of the cohort people, per channel, step and copy variant. A reply is
# credited to the last step of its channel family (LinkedIn or email) sent before it.
_STEPS_SQL = f"""
    WITH li AS (
        SELECT * FROM unnest(%(li_ids)s::bigint[], %(li_replies)s::timestamptz[]) AS t(deal_id, reply_at)
    ),
    em AS (
        SELECT * FROM unnest(%(em_ids)s::bigint[], %(em_replies)s::timestamptz[]) AS t(deal_id, reply_at)
    ),
    sent AS (
        SELECT o.id, o.channel, o.step_index, o.variant_key, o.sent_at, d.id AS deal_id,
               d.campaign_id, d.lead_id, d.connected_at IS NOT NULL AS accepted,
               o.channel = 'gmail' AS is_email,
               CASE WHEN o.channel = 'gmail' THEN em.reply_at ELSE li.reply_at END AS reply_at
          FROM {_DELIVERY} o
          JOIN {_ENROLL} e ON e.id = o.enrollment_id
          JOIN {_DEAL} d ON d.id = e.deal_id
          LEFT JOIN li ON li.deal_id = d.id
          LEFT JOIN em ON em.deal_id = d.id
         WHERE o.status = 'sent'
           AND CASE WHEN o.channel = 'gmail' THEN em.deal_id IS NOT NULL ELSE li.deal_id IS NOT NULL END
    ),
    credited AS (
        SELECT DISTINCT ON (s.deal_id, s.is_email) s.id
          FROM sent s
         WHERE s.reply_at IS NOT NULL AND s.sent_at < s.reply_at
         ORDER BY s.deal_id, s.is_email, s.sent_at DESC, s.id DESC
    )
    SELECT s.channel, s.step_index AS step, s.variant_key AS variant,
           count(*) AS sent,
           count(*) FILTER (WHERE s.accepted) AS accepted,
           count(*) FILTER (WHERE s.id IN (SELECT id FROM credited)) AS replied,
           count(*) FILTER (WHERE s.is_email AND EXISTS (
               SELECT 1 FROM {_NOTICE} n
                WHERE n.delivery_id = s.id AND n.campaign_id = s.campaign_id
                  AND n.lead_id = s.lead_id AND n.kind = 'hard')) AS hard_bounced
      FROM sent s
     GROUP BY s.channel, s.step_index, s.variant_key
"""

# One row per bounced person (campaign and Lead) of the email cohort: the first hard
# notice, or the first temporary one when there is no hard notice.
_BOUNCED_SQL = f"""
    SELECT n.recipient, l.first_name, l.last_name, l.company_name, n.kind, n.reason, n.status_code,
           n.received_at, o.step_index AS step, n.match_rule AS matched_by,
           (SELECT count(*) FROM {_DELIVERY} s
              JOIN {_ENROLL} se ON se.id = s.enrollment_id
              JOIN {_DEAL} sd ON sd.id = se.deal_id
             WHERE sd.campaign_id = n.campaign_id AND sd.lead_id = n.lead_id
               AND s.channel = 'gmail' AND s.status = 'sent'
               AND s.sent_at > n.received_at) AS emails_after_bounce,
           EXISTS (SELECT 1 FROM {_DELIVERY} q
                     JOIN {_ENROLL} qe ON qe.id = q.enrollment_id
                     JOIN {_DEAL} qd ON qd.id = qe.deal_id
                    WHERE qd.campaign_id = n.campaign_id AND qd.lead_id = n.lead_id
                      AND q.channel = 'gmail' AND q.status IN ('planned', 'queued')) AS later_step_queued,
           count(*) OVER () AS total
      FROM (SELECT DISTINCT ON (n.campaign_id, n.lead_id) n.*
              FROM {_NOTICE} n
              JOIN {_DEAL} d ON d.campaign_id = n.campaign_id AND d.lead_id = n.lead_id
             WHERE d.id = ANY(%(ids)s)
             ORDER BY n.campaign_id, n.lead_id, (n.kind = 'hard') DESC, n.received_at, n.id) n
      JOIN crm_lead l ON l.id = n.lead_id
      LEFT JOIN {_DELIVERY} o ON o.id = n.delivery_id
     ORDER BY n.received_at DESC, n.id DESC
     LIMIT %(limit)s
"""


# --- aggregation -------------------------------------------------------------------


def _cohort(rows: list[dict], lo: datetime | None, hi: datetime | None) -> Counter:
    """Funnel counts for the people whose LinkedIn or email cohort start falls in [lo, hi)."""
    c = Counter()
    for r in rows:
        if _within(r["invited_at"], lo, hi):
            c["invited"] += 1
            if r["connected_at"] is not None:
                c["accepted"] += 1
                if r["linkedin_reply_at"] is not None:
                    c["linkedin_replied"] += 1
        if _within(r["email_start"], lo, hi):
            c["reached"] += 1
            if r["has_email"]:
                c["found"] += 1
            elif r["tried"]:
                c["not_found"] += 1
            else:
                c["no_answer"] += 1
            if r["first_sent"] is not None:
                c["emailed"] += 1
                if r["hard_at"] is not None:
                    c["hard_bounced"] += 1
                if r["email_reply_at"] is not None:
                    c["email_replied"] += 1
    return c


def _active(c: Counter) -> bool:
    return bool(c["invited"] or c["reached"])


def _kpis(c: Counter) -> dict:
    return {
        "invites": c["invited"],
        "acceptance_rate": pct(c["accepted"], c["invited"]),
        "linkedin_reply_rate": pct(c["linkedin_replied"], c["accepted"]),
        "people_emailed": c["emailed"],
        "hard_bounce_rate": pct(c["hard_bounced"], c["emailed"]),
        "email_reply_rate": pct(c["email_replied"], c["emailed"]),
    }


def _rates(c: Counter) -> dict:
    return {
        "acceptance_rate": _stat(c["accepted"], c["invited"]),
        "linkedin_reply_rate": _stat(c["linkedin_replied"], c["accepted"]),
        "hard_bounce_rate": _stat(c["hard_bounced"], c["emailed"]),
        "email_reply_rate": _stat(c["email_replied"], c["emailed"]),
    }


def _step_rates(channel: str, c: Counter) -> dict:
    linkedin = channel != "gmail"
    return {
        "acceptance_rate": _stat(c["accepted"], c["sent"]) if channel == "linkedin_connect" else None,
        "linkedin_reply_rate": _stat(c["replied"], c["accepted"]) if linkedin else None,
        "hard_bounce_rate": None if linkedin else _stat(c["hard_bounced"], c["sent"]),
        "email_reply_rate": None if linkedin else _stat(c["replied"], c["sent"]),
    }


def _campaign_row(campaign: dict, c: Counter) -> dict:
    bound = campaign["bound"]

    def email(value):
        return value if bound else None

    return {
        "id": campaign["id"],
        "name": campaign["name"],
        "sender": campaign["sender"],
        "status": campaign["status"],
        "version_bound": bound,
        "invited": c["invited"],
        "accepted": c["accepted"],
        "accepted_pct": pct(c["accepted"], c["invited"]),
        "linkedin_replied": c["linkedin_replied"],
        "linkedin_replied_pct": pct(c["linkedin_replied"], c["accepted"]),
        "reached": c["reached"],
        "emailed": email(c["emailed"]),
        "hard_bounced": email(c["hard_bounced"]),
        "hard_bounced_pct": email(pct(c["hard_bounced"], c["emailed"])),
        "email_replied": email(c["email_replied"]),
        "email_replied_pct": email(pct(c["email_replied"], c["emailed"])),
    }


def _series(facts: list[dict], emails_sent: list[dict], start: datetime | None, now: datetime) -> tuple[str, dict]:
    weekly = start is None

    def bucket(day: date) -> date:
        return day - timedelta(days=day.weekday()) if weekly else day

    counts: dict[str, Counter] = {name: Counter() for name in SERIES}
    events = {
        "invites": lambda r: r["invited_at"],
        "acceptances": lambda r: r["connected_at"] if r["invited_at"] is not None else None,
        "linkedin_replies": lambda r: r["linkedin_reply_at"],
        "email_replies": lambda r: r["email_reply_at"],
        "hard_bounces": lambda r: r["hard_at"],
    }
    for r in facts:
        for name, when in events.items():
            ts = when(r)
            if _within(ts, start, None):
                counts[name][bucket(_local_day(ts))] += 1
    for r in emails_sent:
        counts["emails_sent"][bucket(r["day"])] += r["sent"]

    last = bucket(_local_day(now))
    if weekly:
        seen = [day for c in counts.values() for day in c]
        first = min(seen) if seen else None
    else:
        first = start.astimezone(TIMEZONE).date()
    buckets = []
    if first is not None:
        step = timedelta(days=7 if weekly else 1)
        day = first
        while day <= last:
            buckets.append(day)
            day += step
    series = {"buckets": [d.isoformat() for d in buckets]}
    for name in SERIES:
        series[name] = [counts[name][d] for d in buckets]
    return ("week" if weekly else "day"), series


def build_board(conn, filters: BoardFilters, now: datetime) -> dict:
    start, previous_start = _window(filters.date_range, now)

    campaigns = _rows(conn, _CAMPAIGNS_SQL, {"status": filters.status})
    for row in campaigns:
        row["sender"] = _sender_label(row["username"])
    options = [row for row in campaigns if filters.sender == "all" or row["sender"] == filters.sender]
    chosen = [row for row in options if filters.campaign is None or row["id"] == filters.campaign]
    by_id = {row["id"]: row for row in chosen}
    ids = list(by_id)

    icp_options = [r["icp"] for r in _rows(conn, _ICP_OPTIONS_SQL, {"ids": ids})]
    facts = _rows(conn, _FACTS_SQL, {"ids": ids, "icp": filters.icp, "since": previous_start})
    emails_sent = _rows(
        conn, _EMAILS_SENT_SQL, {"ids": ids, "icp": filters.icp, "start": start, "tz": TIMEZONE_NAME}
    )

    current = _cohort(facts, start, None)
    previous = _cohort(facts, previous_start, start) if start is not None else None
    linkedin_cohort = [r for r in facts if _within(r["invited_at"], start, None)]
    email_cohort = [r for r in facts if _within(r["email_start"], start, None)]
    emailed_cohort = [r for r in email_cohort if r["first_sent"] is not None]

    per_campaign: dict[int, list[dict]] = defaultdict(list)
    per_icp: dict[str | None, list[dict]] = defaultdict(list)
    per_sender: dict[str, list[dict]] = defaultdict(list)
    for r in facts:
        per_campaign[r["campaign_id"]].append(r)
        per_icp[r["icp"]].append(r)
        per_sender[by_id[r["campaign_id"]]["sender"]].append(r)

    campaign_rows, excluded_unbound = [], 0
    for cid, rows in per_campaign.items():
        c = _cohort(rows, start, None)
        if not _active(c):
            continue
        campaign_rows.append(_campaign_row(by_id[cid], c))
        if not by_id[cid]["bound"] and c["reached"]:
            excluded_unbound += 1
    campaign_rows.sort(key=lambda row: (-row["invited"], -row["id"]))

    icp_rows = []
    for key in sorted(per_icp, key=lambda k: (k is None, k or "")):
        c = _cohort(per_icp[key], start, None)
        if _active(c):
            icp_rows.append({"icp": key, "metrics": _rates(c)})
    sender_rows = []
    for key in sorted(per_sender):
        c = _cohort(per_sender[key], start, None)
        if _active(c):
            sender_rows.append({"sender": key, "metrics": _rates(c)})

    step_counts = _rows(
        conn,
        _STEPS_SQL,
        {
            "li_ids": [r["id"] for r in linkedin_cohort],
            "li_replies": [r["linkedin_reply_at"] for r in linkedin_cohort],
            "em_ids": [r["id"] for r in emailed_cohort],
            "em_replies": [r["email_reply_at"] for r in emailed_cohort],
        },
    )
    order = lambda r: (_CHANNEL_ORDER.get(r["channel"], 9), r["channel"], r["step"], r.get("variant", ""))  # noqa: E731
    variant_rows, steps = [], defaultdict(Counter)
    for r in sorted(step_counts, key=order):
        c = Counter({k: r[k] for k in ("sent", "accepted", "replied", "hard_bounced")})
        variant_rows.append(
            {"channel": r["channel"], "step": r["step"], "variant": r["variant"], "metrics": _step_rates(r["channel"], c)}
        )
        steps[(r["channel"], r["step"])].update(c)
    step_rows = [
        {"channel": channel, "step": step, "metrics": _step_rates(channel, c)}
        for (channel, step), c in steps.items()
    ]

    reasons = Counter(r["hard_reason"] for r in emailed_cohort if r["hard_at"] is not None)
    bounce_reasons = [
        {"reason": reason, "people": people}
        for reason, people in sorted(reasons.items(), key=lambda item: (-item[1], item[0]))
    ]

    bounced_rows = _rows(conn, _BOUNCED_SQL, {"ids": [r["id"] for r in emailed_cohort], "limit": BOUNCED_LIMIT})
    bounced_total = bounced_rows[0]["total"] if bounced_rows else 0
    bounced = [
        {
            "recipient": r["recipient"],
            "name": f"{r['first_name']} {r['last_name']}".strip(),
            "company": r["company_name"],
            "kind": r["kind"],
            "reason": r["reason"],
            "status_code": r["status_code"],
            "received_at": r["received_at"].isoformat(),
            "step": r["step"],
            "matched_by": r["matched_by"],
            "emails_after_bounce": r["emails_after_bounce"],
            "later_step_queued": r["later_step_queued"],
        }
        for r in bounced_rows
    ]

    bucket, series = _series(facts, emails_sent, start, now)
    mailboxes = {
        mailbox: {key: _iso(value) for key, value in scan.items()} for mailbox, scan in store.last_scans(conn).items()
    }

    return {
        "filters": {
            "range": filters.date_range,
            "sender": filters.sender,
            "status": filters.status,
            "campaign": filters.campaign,
            "icp": filters.icp,
            "start": _iso(start),
            "previous_start": _iso(previous_start),
            "end": now.isoformat(),
            "bucket": bucket,
            "campaign_options": [
                {"id": row["id"], "name": row["name"], "sender": row["sender"], "status": row["status"]}
                for row in options
            ],
            "icp_options": icp_options,
        },
        "kpis": {"current": _kpis(current), "previous": None if previous is None else _kpis(previous)},
        "series": series,
        "funnels": {
            "linkedin": {
                "invited": current["invited"],
                "accepted": current["accepted"],
                "replied": current["linkedin_replied"],
            },
            "email": {
                "reached": current["reached"],
                "found": current["found"],
                "not_found": current["not_found"],
                "no_answer": current["no_answer"],
                "emailed": current["emailed"],
                "hard_bounced": current["hard_bounced"],
                "delivered": current["emailed"] - current["hard_bounced"],
                "replied": current["email_replied"],
            },
        },
        "campaigns": campaign_rows,
        "breakdowns": {"icp": icp_rows, "step": step_rows, "variant": variant_rows, "sender": sender_rows},
        "bounce_reasons": bounce_reasons,
        "bounced": {"rows": bounced, "more": bounced_total - len(bounced)},
        "excluded_unbound": excluded_unbound,
        "mailboxes": mailboxes,
    }
