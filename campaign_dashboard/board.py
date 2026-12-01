"""Everything the board page needs for one filter state. Raw SQL, never commits, no Django.

Every count is a number of people (a person in two campaigns counts once in each), not
of notices or messages. A bounce notice without a campaign link is never counted.

Funnels, rates, the campaign table, the breakdowns and the bounce reasons are cohorts:
LinkedIn people whose invitation was sent in the range, email people whose email stage
started in the range (the earliest address-lookup Task or Gmail delivery; for a deal with
no enrollment, also a Gmail follow-up Task), each followed to later steps whenever those
happened. The previous period's cohort is followed only until the current range starts,
so both periods get the same time to convert. The charts over time count events on the
Toronto day (or Monday-started week) they happened. The bounced-address list is an action
list: people whose first notice linked to a campaign arrived in the range.

`build_board` always runs QUERY_COUNT statements, however many campaigns match: per-deal
facts come back in one query and are aggregated here, and the per-step query receives
the cohort as arrays.
"""

import dataclasses
import re
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

from psycopg.rows import dict_row
from zoneinfo import ZoneInfo

from campaign_dashboard import store
from linkedin.operators import resolve_operator

TIMEZONE_NAME = "America/Toronto"
TIMEZONE = ZoneInfo(TIMEZONE_NAME)
RANGES = ("7d", "30d", "90d", "month", "all")
SENDERS = ("all", "Arian", "Eddy", "Athena", "Leili")
STATUSES = ("all", "active", "disabled", "finished")
# campaigns with people never contacted yet ("yes"), or none left ("no")
LEFT_FILTERS = ("all", "yes", "no")
BOUNCED_LIMIT = 200
QUERY_COUNT = 7
ICP_OPTION_LIMIT = 30
SERIES = (
    "invites", "acceptances", "emails_sent", "people_emailed", "linkedin_replies", "email_replies", "hard_bounces",
)
_RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90}
_MAX_CAMPAIGN_ID = 999_999_999
_ICP_KEY = re.compile(r"[a-z0-9][a-z0-9._:-]{0,159}", re.IGNORECASE | re.ASCII)
# Every rate on the page: metric -> (numerator, denominator) cohort counts.
RATES = {
    "acceptance_rate": ("accepted", "invited"),
    "linkedin_reply_rate": ("linkedin_replied", "accepted"),
    "hard_bounce_rate": ("hard_bounced", "emailed"),
    "email_reply_rate": ("email_replied", "emailed"),
}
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
    left: str = "all"

    def __post_init__(self):
        if self.date_range not in RANGES:
            raise ValueError("unknown date range")
        if self.sender not in SENDERS:
            raise ValueError("unknown sender")
        if self.status not in STATUSES:
            raise ValueError("unknown status")
        if self.left not in LEFT_FILTERS:
            raise ValueError("unknown people-left filter")
        if self.campaign is not None and (
            type(self.campaign) is not int or not 1 <= self.campaign <= _MAX_CAMPAIGN_ID
        ):
            raise ValueError("bad campaign id")
        if self.icp is not None and not (isinstance(self.icp, str) and _ICP_KEY.fullmatch(self.icp)):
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
            left=first("left") or "all",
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


def _day_or_none(ts: datetime | None) -> str | None:
    return None if ts is None else _local_day(ts).isoformat()


def _within(ts: datetime | None, lo: datetime | None, hi: datetime | None) -> bool:
    return ts is not None and (lo is None or ts >= lo) and (hi is None or ts < hi)


def _by(ts: datetime | None, until: datetime | None) -> bool:
    """The outcome happened, and before the observation cutoff when there is one."""
    return ts is not None and (until is None or ts < until)


def _window(date_range: str, now: datetime) -> tuple[datetime | None, datetime | None]:
    """The range start (Toronto midnight, in UTC) and the start of the previous period of the same real length."""
    if date_range == "all":
        return None, None
    today = _local_day(now)
    if date_range == "month":
        first_day = today.replace(day=1)
    else:
        first_day = today - timedelta(days=_RANGE_DAYS[date_range] - 1)
    # in UTC, so the subtraction is elapsed time even when the two periods straddle a DST change
    start = datetime.combine(first_day, time(), TIMEZONE).astimezone(timezone.utc)
    return start, start - (now - start)


# --- queries -----------------------------------------------------------------------

# Each campaign's first and last outreach, all time: invitations, sent messages, and the
# daemon's connect/follow-up log (the only record older campaigns have of follow-ups).
# A campaign row has no timestamps of its own, so "created" is when its first person was
# added and "updated" the latest change to any of its people or their messages.
# "Left to contact" counts people still waiting for a first touch: not yet invited (state
# Qualified or Ready to Connect, no invitation), not disqualified, and no message of theirs
# sent or possibly sent. A failed message does not count as contact; it may be retried.
_CAMPAIGNS_SQL = f"""
    SELECT c.id, c.name, c.status, u.username,
           (c.active_message_version_id IS NOT NULL OR EXISTS (
               SELECT 1 FROM {_ENROLL} e JOIN {_DEAL} d ON d.id = e.deal_id
                WHERE d.campaign_id = c.id)) AS bound,
           LEAST(i.first_at, s.first_at, a.first_at) AS started_at,
           GREATEST(i.last_at, s.last_at, a.last_at) AS last_sent_at,
           p.created_at,
           GREATEST(p.updated_at, s.touched_at) AS updated_at,
           coalesce(p.people, 0) AS people,
           coalesce(p.left_to_contact, 0) AS left_to_contact
      FROM linkedin_campaign c
      LEFT JOIN auth_user u ON u.id = c.user_id
      LEFT JOIN (SELECT campaign_id, min(invitation_sent_at) AS first_at, max(invitation_sent_at) AS last_at
                   FROM {_DEAL} WHERE invitation_sent_at IS NOT NULL GROUP BY 1) i ON i.campaign_id = c.id
      LEFT JOIN (SELECT d.campaign_id,
                        min(o.sent_at) FILTER (WHERE o.status = 'sent' AND o.sent_at IS NOT NULL) AS first_at,
                        max(o.sent_at) FILTER (WHERE o.status = 'sent' AND o.sent_at IS NOT NULL) AS last_at,
                        max(o.updated_at) AS touched_at
                   FROM {_DELIVERY} o
                   JOIN {_ENROLL} e ON e.id = o.enrollment_id
                   JOIN {_DEAL} d ON d.id = e.deal_id
                  GROUP BY 1) s ON s.campaign_id = c.id
      LEFT JOIN (SELECT d.campaign_id, count(*) AS people,
                        count(*) FILTER (WHERE d.state IN ('Qualified', 'Ready to Connect')
                                           AND d.invitation_sent_at IS NULL
                                           AND NOT l.disqualified
                                           AND x.deal_id IS NULL) AS left_to_contact,
                        min(d.creation_date) AS created_at, max(d.update_date) AS updated_at
                   FROM {_DEAL} d
                   JOIN crm_lead l ON l.id = d.lead_id
                   LEFT JOIN (SELECT DISTINCT e.deal_id
                                FROM {_DELIVERY} o JOIN {_ENROLL} e ON e.id = o.enrollment_id
                               WHERE o.status IN ('sent', 'sending', 'unclear')) x ON x.deal_id = d.id
                  GROUP BY 1) p ON p.campaign_id = c.id
      LEFT JOIN (SELECT campaign_id, min(created_at) AS first_at, max(created_at) AS last_at
                   FROM linkedin_actionlog WHERE action_type IN ('connect', 'follow_up')
                  GROUP BY 1) a ON a.campaign_id = c.id
     WHERE (%(status)s = 'all' OR c.status = %(status)s)
     ORDER BY c.id DESC
"""

_ICP_OPTIONS_SQL = f"""
    SELECT e.audience_key AS icp, count(*) AS people
      FROM {_ENROLL} e JOIN {_DEAL} d ON d.id = e.deal_id
     WHERE d.campaign_id = ANY(%(ids)s)
     GROUP BY 1
     ORDER BY 2 DESC, 1
"""

# One row per deal with anything on or after %(since)s. The LinkedIn reply is the first
# inbound LinkedIn message after the invitation of an accepted person; the email reply is
# the first inbound Gmail message after the first email; the hard bounce is the first
# permanent-failure notice linked to this campaign and Lead (emailed people only).
#
# Set-based on purpose: each lookup is one grouped pass (hash join + GROUP BY or DISTINCT
# ON) joined once to the deals. There is no correlated subquery or LATERAL, whose
# per-deal loops made this query cost seconds on the real database whatever the range.
# The reply lookups read the base tables (not the `deals` CTE) so the planner has real
# column statistics and chooses hash joins; the CTEs are inlined, not materialised.
_FACTS_SQL = f"""
    WITH deals AS NOT MATERIALIZED (
        SELECT d.id, d.campaign_id, d.lead_id, d.invitation_sent_at AS invited_at, d.connected_at,
               e.id AS enrollment_id, e.audience_key AS icp
          FROM {_DEAL} d
          LEFT JOIN {_ENROLL} e ON e.deal_id = d.id
         WHERE d.campaign_id = ANY(%(ids)s)
           AND (%(icp)s::text IS NULL OR e.audience_key = %(icp)s::text)
    ),
    lookups AS (
        SELECT t.payload->>'deal_id' AS deal_key,
               min(t.created_at) FILTER (WHERE t.task_type = 'enrich_email') AS lookup_at,
               min(t.created_at) FILTER (WHERE t.task_type = 'gmail_follow_up') AS followup_at
          FROM linkedin_task t
         WHERE t.task_type IN ('enrich_email', 'gmail_follow_up')
         GROUP BY 1
    ),
    gmail AS NOT MATERIALIZED (
        SELECT o.enrollment_id, min(o.created_at) AS first_created,
               min(o.sent_at) FILTER (WHERE o.status = 'sent' AND o.sent_at IS NOT NULL) AS first_sent
          FROM {_DELIVERY} o
         WHERE o.channel = 'gmail'
         GROUP BY o.enrollment_id
    ),
    linkedin_replies AS (
        SELECT d.id AS deal_id, min(m.sent_at) AS reply_at
          FROM {_DEAL} d
          JOIN crm_message m ON m.lead_id = d.lead_id AND m.source = 'linkedin' AND m.direction = 'inbound'
                            AND m.sent_at > d.invitation_sent_at
         WHERE d.campaign_id = ANY(%(ids)s)
           AND d.invitation_sent_at IS NOT NULL AND d.connected_at IS NOT NULL
         GROUP BY d.id
    ),
    email_replies AS (
        SELECT d.id AS deal_id, min(m.sent_at) AS reply_at
          FROM {_DEAL} d
          JOIN {_ENROLL} e ON e.deal_id = d.id
          JOIN gmail g ON g.enrollment_id = e.id
          JOIN crm_message m ON m.lead_id = d.lead_id AND m.source = 'gmail' AND m.direction = 'inbound'
                            AND m.sent_at > g.first_sent
         WHERE d.campaign_id = ANY(%(ids)s)
         GROUP BY d.id
    ),
    hard AS (
        SELECT DISTINCT ON (n.campaign_id, n.lead_id) n.campaign_id, n.lead_id, n.received_at, n.reason
          FROM {_NOTICE} n
         WHERE n.kind = 'hard' AND n.campaign_id IS NOT NULL AND n.lead_id IS NOT NULL
         ORDER BY n.campaign_id, n.lead_id, n.received_at, n.id
    ),
    facts AS (
        SELECT d.id, d.campaign_id, d.icp, d.invited_at, d.connected_at,
               COALESCE(l.email, '') <> '' AS has_email,
               CASE WHEN jsonb_typeof(l.email_providers_tried) = 'array'
                    THEN jsonb_array_length(l.email_providers_tried) ELSE 0 END > 0 AS tried,
               LEAST(lk.lookup_at, g.first_created,
                     CASE WHEN d.enrollment_id IS NULL THEN lk.followup_at END) AS email_start,
               g.first_sent,
               lr.reply_at AS linkedin_reply_at,
               er.reply_at AS email_reply_at,
               CASE WHEN g.first_sent IS NOT NULL THEN h.received_at END AS hard_at,
               CASE WHEN g.first_sent IS NOT NULL THEN h.reason END AS hard_reason
          FROM deals d
          JOIN crm_lead l ON l.id = d.lead_id
          LEFT JOIN lookups lk ON lk.deal_key = d.id::text
          LEFT JOIN gmail g ON g.enrollment_id = d.enrollment_id
          LEFT JOIN linkedin_replies lr ON lr.deal_id = d.id
          LEFT JOIN email_replies er ON er.deal_id = d.id
          LEFT JOIN hard h ON h.campaign_id = d.campaign_id AND h.lead_id = d.lead_id
         WHERE d.invited_at IS NOT NULL OR lk.lookup_at IS NOT NULL OR g.first_created IS NOT NULL
            OR (d.enrollment_id IS NULL AND lk.followup_at IS NOT NULL)
    )
    SELECT id, campaign_id, icp, invited_at, connected_at, has_email, tried, email_start, first_sent,
           linkedin_reply_at, email_reply_at, hard_at, hard_reason
      FROM facts
     WHERE %(since)s::timestamptz IS NULL
        OR GREATEST(invited_at, connected_at, linkedin_reply_at, email_start, first_sent, email_reply_at, hard_at)
           >= %(since)s::timestamptz
"""

_EMAILS_SENT_SQL = f"""
    SELECT (o.sent_at AT TIME ZONE %(tz)s)::date AS day, count(*) AS sent
      FROM {_DELIVERY} o
      JOIN {_ENROLL} e ON e.id = o.enrollment_id
      JOIN {_DEAL} d ON d.id = e.deal_id
     WHERE d.campaign_id = ANY(%(ids)s)
       AND (%(icp)s::text IS NULL OR e.audience_key = %(icp)s::text)
       AND o.channel = 'gmail' AND o.status = 'sent' AND o.sent_at IS NOT NULL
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
         WHERE o.status = 'sent' AND o.sent_at IS NOT NULL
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

# The action list: one row per bounced person (campaign and Lead) in the filtered set whose
# first notice linked to that campaign arrived in the range. The row shows the person's
# first hard notice, or the first temporary one when there is no hard notice.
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
      FROM (SELECT DISTINCT ON (n.campaign_id, n.lead_id) n.*,
                   min(n.received_at) OVER (PARTITION BY n.campaign_id, n.lead_id) AS first_received
              FROM {_NOTICE} n
              JOIN {_DEAL} d ON d.campaign_id = n.campaign_id AND d.lead_id = n.lead_id
              LEFT JOIN {_ENROLL} e ON e.deal_id = d.id
             WHERE d.campaign_id = ANY(%(ids)s)
               AND (%(icp)s::text IS NULL OR e.audience_key = %(icp)s::text)
             ORDER BY n.campaign_id, n.lead_id, (n.kind = 'hard') DESC, n.received_at, n.id) n
      JOIN crm_lead l ON l.id = n.lead_id
      LEFT JOIN {_DELIVERY} o ON o.id = n.delivery_id
     WHERE %(start)s::timestamptz IS NULL OR n.first_received >= %(start)s::timestamptz
     ORDER BY n.received_at DESC, n.id DESC
     LIMIT %(limit)s
"""


# --- aggregation -------------------------------------------------------------------


def _cohort(rows: list[dict], lo: datetime | None, hi: datetime | None) -> Counter:
    """Funnel counts for the people whose LinkedIn or email cohort start falls in [lo, hi).

    Later steps count only when they happened before `hi` (the previous period stops
    being observed where the current range starts); the current range has no cutoff.
    """
    c = Counter()
    for r in rows:
        if _within(r["invited_at"], lo, hi):
            c["invited"] += 1
            if _by(r["connected_at"], hi):
                c["accepted"] += 1
                if _by(r["linkedin_reply_at"], hi):
                    c["linkedin_replied"] += 1
        if _within(r["email_start"], lo, hi):
            c["reached"] += 1
            if r["has_email"]:
                c["found"] += 1
            elif r["tried"]:
                c["not_found"] += 1
            else:
                c["no_answer"] += 1
            if _by(r["first_sent"], hi):
                c["emailed"] += 1
                if _by(r["hard_at"], hi):
                    c["hard_bounced"] += 1
                if _by(r["email_reply_at"], hi):
                    c["email_replied"] += 1
    return c


def _active(c: Counter) -> bool:
    return bool(c["invited"] or c["reached"])


def _left_matches(campaign: dict, left: str) -> bool:
    """The people-left filter; "no" means everyone was contacted, so it needs people."""
    if left == "yes":
        return campaign["left_to_contact"] > 0
    if left == "no":
        return campaign["people"] > 0 and campaign["left_to_contact"] == 0
    return True


def _rates(c: Counter) -> dict:
    """The one place a cohort's rates are computed; KPIs, campaign rows and breakdowns read it."""
    return {metric: _stat(c[part], c[whole]) for metric, (part, whole) in RATES.items()}


def _kpis(c: Counter) -> dict:
    rates = _rates(c)
    return {
        "invites": c["invited"],
        "acceptance_rate": rates["acceptance_rate"]["rate"],
        "linkedin_reply_rate": rates["linkedin_reply_rate"]["rate"],
        "people_emailed": c["emailed"],
        "hard_bounce_rate": rates["hard_bounce_rate"]["rate"],
        "email_reply_rate": rates["email_reply_rate"]["rate"],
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
    rates = _rates(c)

    def email(value):
        return value if bound else None

    return {
        "id": campaign["id"],
        "name": campaign["name"],
        "sender": campaign["sender"],
        "status": campaign["status"],
        "started_on": _day_or_none(campaign["started_at"]),
        "last_sent_on": _day_or_none(campaign["last_sent_at"]),
        "created_on": _day_or_none(campaign["created_at"]),
        "updated_on": _day_or_none(campaign["updated_at"]),
        "people": campaign["people"],
        "left_to_contact": campaign["left_to_contact"],
        "version_bound": bound,
        "invited": c["invited"],
        "accepted": c["accepted"],
        "accepted_pct": rates["acceptance_rate"]["rate"],
        "linkedin_replied": c["linkedin_replied"],
        "linkedin_replied_pct": rates["linkedin_reply_rate"]["rate"],
        "reached": c["reached"],
        "emailed": email(c["emailed"]),
        "hard_bounced": email(c["hard_bounced"]),
        "hard_bounced_pct": email(rates["hard_bounce_rate"]["rate"]),
        "email_replied": email(c["email_replied"]),
        "email_replied_pct": email(rates["email_reply_rate"]["rate"]),
    }


def _series(facts: list[dict], emails_sent: list[dict], start: datetime | None, now: datetime) -> tuple[str, dict]:
    weekly = start is None

    def bucket(day: date) -> date:
        return day - timedelta(days=day.weekday()) if weekly else day

    counts: dict[str, Counter] = {name: Counter() for name in SERIES}
    events = {
        "invites": lambda r: r["invited_at"],
        "acceptances": lambda r: r["connected_at"] if r["invited_at"] is not None else None,
        "people_emailed": lambda r: r["first_sent"],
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
        first = _local_day(start)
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
    options = [
        row
        for row in campaigns
        if (filters.sender == "all" or row["sender"] == filters.sender) and _left_matches(row, filters.left)
    ]
    chosen = [row for row in options if filters.campaign is None or row["id"] == filters.campaign]
    by_id = {row["id"]: row for row in chosen}
    ids = list(by_id)

    audiences = [r["icp"] for r in _rows(conn, _ICP_OPTIONS_SQL, {"ids": ids})]
    icp_options = audiences[:ICP_OPTION_LIMIT]
    if filters.icp in audiences and filters.icp not in icp_options:
        icp_options.append(filters.icp)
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

    # With the people-left filter on, every matching campaign is listed, even one with
    # nothing in the range (a campaign not started yet is exactly what that filter finds).
    campaign_rows = []
    for cid, row in by_id.items():
        c = _cohort(per_campaign.get(cid, []), start, None)
        if _active(c) or filters.left != "all":
            campaign_rows.append(_campaign_row(row, c))
    excluded_unbound = sum(1 for row in campaign_rows if not row["version_bound"])
    campaign_rows.sort(key=lambda row: (row["last_sent_on"] or "", row["id"]), reverse=True)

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

    bounced_rows = _rows(
        conn, _BOUNCED_SQL, {"ids": ids, "icp": filters.icp, "start": start, "limit": BOUNCED_LIMIT}
    )
    bounced_total = bounced_rows[0]["total"] if bounced_rows else 0
    bounced = [
        {
            "recipient": r["recipient"],
            "name": f"{r['first_name']} {r['last_name']}".strip(),
            "company": r["company_name"],
            "kind": r["kind"],
            "reason": r["reason"],
            "status_code": r["status_code"],
            "received_day": _local_day(r["received_at"]).isoformat(),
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
            "left": filters.left,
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
