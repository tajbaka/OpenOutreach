"""Per-campaign LinkedIn and email funnels in raw SQL. Takes an open psycopg connection, never commits.

Every count is a number of people (Leads), not of notices or messages. A bounce
notice without a campaign link is never counted in a campaign.
"""

from datetime import datetime, timedelta

from psycopg.rows import dict_row

from linkedin.operators import resolve_operator

SENDERS = ("all", "Arian", "Eddy", "Athena", "Leili")
STATUSES = ("all", "active", "disabled", "finished")
_ATTACHMENT_HOLD = "Attachment hold: "

_DEAL = "crm_deal"
_ENROLL = "linkedin_campaignmessageenrollment"
_DELIVERY = "linkedin_outbounddelivery"
_NOTICE = "email_bounces_bouncenotice"


def _cursor(conn):
    return conn.cursor(row_factory=dict_row)


def pct(part: int, whole: int) -> float | None:
    if not whole:
        return None
    return round(100 * part / whole, 1)


def _sender_label(username: str | None) -> str:
    handle = resolve_operator(username)
    return "Eddy" if handle == "Chuka" else handle


def _rows(conn, sql: str, params: dict) -> list[dict]:
    with _cursor(conn) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def list_campaigns(conn, *, sender: str, status: str, days: int | None, now: datetime) -> list[dict]:
    if sender not in SENDERS:
        raise ValueError(f"unknown sender filter: {sender!r}")
    if status not in STATUSES:
        raise ValueError(f"unknown status filter: {status!r}")
    cutoff = None if days is None else now - timedelta(days=days)

    campaigns = _rows(
        conn,
        f"""
        SELECT c.id, c.name, c.status, u.username,
               (c.active_message_version_id IS NOT NULL OR EXISTS (
                   SELECT 1 FROM {_ENROLL} e JOIN {_DEAL} d ON d.id = e.deal_id
                   WHERE d.campaign_id = c.id)) AS bound,
               GREATEST(
                   (SELECT max(d.invitation_sent_at) FROM {_DEAL} d WHERE d.campaign_id = c.id),
                   (SELECT max(o.sent_at) FROM {_DELIVERY} o
                      JOIN {_ENROLL} e ON e.id = o.enrollment_id
                      JOIN {_DEAL} d ON d.id = e.deal_id
                     WHERE d.campaign_id = c.id)
               ) AS last_activity
          FROM linkedin_campaign c
          LEFT JOIN auth_user u ON u.id = c.user_id
         WHERE (%(status)s = 'all' OR c.status = %(status)s)
           AND (%(cutoff)s::timestamptz IS NULL
                OR EXISTS (SELECT 1 FROM {_DEAL} d
                            WHERE d.campaign_id = c.id AND d.invitation_sent_at >= %(cutoff)s::timestamptz)
                OR EXISTS (SELECT 1 FROM {_DELIVERY} o
                             JOIN {_ENROLL} e ON e.id = o.enrollment_id
                             JOIN {_DEAL} d ON d.id = e.deal_id
                            WHERE d.campaign_id = c.id AND o.sent_at >= %(cutoff)s::timestamptz))
         ORDER BY last_activity DESC NULLS LAST, c.id DESC
        """,
        {"status": status, "cutoff": cutoff},
    )
    for row in campaigns:
        row["sender"] = _sender_label(row["username"])
    if sender != "all":
        campaigns = [row for row in campaigns if row["sender"] == sender]
    if not campaigns:
        return []
    ids = [row["id"] for row in campaigns]
    p = {"ids": ids}

    linkedin = {
        r["campaign_id"]: r
        for r in _rows(
            conn,
            f"""
            SELECT d.campaign_id,
                   count(*) FILTER (WHERE d.invitation_sent_at IS NOT NULL) AS invited,
                   count(*) FILTER (WHERE d.invitation_sent_at IS NOT NULL
                                      AND d.connected_at IS NOT NULL) AS accepted,
                   count(*) FILTER (WHERE d.invitation_sent_at IS NOT NULL
                                      AND d.connected_at IS NOT NULL
                                      AND EXISTS (SELECT 1 FROM crm_message m
                                                   WHERE m.lead_id = d.lead_id AND m.source = 'linkedin'
                                                     AND m.direction = 'inbound'
                                                     AND m.sent_at > d.invitation_sent_at)) AS replied
              FROM {_DEAL} d
             WHERE d.campaign_id = ANY(%(ids)s)
             GROUP BY d.campaign_id
            """,
            p,
        )
    }
    followups: dict[int, list[dict]] = {}
    for r in _rows(
        conn,
        f"""
        SELECT d.campaign_id, o.step_index,
               count(*) FILTER (WHERE o.status = 'sent') AS sent,
               count(*) FILTER (WHERE o.status = 'failed') AS failed,
               count(*) FILTER (WHERE o.status = 'unclear') AS unclear
          FROM {_DELIVERY} o
          JOIN {_ENROLL} e ON e.id = o.enrollment_id
          JOIN {_DEAL} d ON d.id = e.deal_id
         WHERE d.campaign_id = ANY(%(ids)s) AND o.channel = 'linkedin_followup'
         GROUP BY d.campaign_id, o.step_index
         ORDER BY d.campaign_id, o.step_index
        """,
        p,
    ):
        followups.setdefault(r["campaign_id"], []).append(
            {"step": r["step_index"], "sent": r["sent"], "failed": r["failed"], "unclear": r["unclear"]}
        )

    lookup = {
        r["campaign_id"]: r
        for r in _rows(
            conn,
            f"""
            WITH campaign_deals AS (
                SELECT d.id::text AS deal_id FROM {_DEAL} d WHERE d.campaign_id = ANY(%(ids)s)
            ),
            lookups AS (
                SELECT DISTINCT t.payload->>'deal_id' AS deal_id
                  FROM linkedin_task t
                 WHERE t.task_type = 'enrich_email'
                   AND t.payload->>'deal_id' IN (SELECT deal_id FROM campaign_deals)
            ),
            holds AS (
                SELECT DISTINCT t.payload->>'deal_id' AS deal_id
                  FROM linkedin_task t
                 WHERE t.task_type = 'gmail_follow_up' AND t.status = 'pending'
                   AND t.error LIKE %(hold)s
                   AND t.payload->>'deal_id' IN (SELECT deal_id FROM campaign_deals)
            ),
            deals AS (
                SELECT d.id, d.campaign_id, COALESCE(l.email, '') <> '' AS has_email,
                       CASE WHEN jsonb_typeof(l.email_providers_tried) = 'array'
                            THEN jsonb_array_length(l.email_providers_tried) ELSE 0 END AS tried,
                       (lk.deal_id IS NOT NULL
                        OR EXISTS (SELECT 1 FROM {_DELIVERY} o
                                     JOIN {_ENROLL} e ON e.id = o.enrollment_id
                                    WHERE e.deal_id = d.id AND o.channel = 'gmail')) AS reached,
                       h.deal_id IS NOT NULL AS held
                  FROM {_DEAL} d
                  JOIN crm_lead l ON l.id = d.lead_id
                  LEFT JOIN lookups lk ON lk.deal_id = d.id::text
                  LEFT JOIN holds h ON h.deal_id = d.id::text
                 WHERE d.campaign_id = ANY(%(ids)s)
            )
            SELECT campaign_id,
                   count(*) FILTER (WHERE reached) AS reached,
                   count(*) FILTER (WHERE reached AND has_email) AS found,
                   count(*) FILTER (WHERE reached AND NOT has_email AND tried > 0) AS not_found,
                   count(*) FILTER (WHERE reached AND NOT has_email AND tried = 0) AS no_answer,
                   count(*) FILTER (WHERE held) AS held
              FROM deals GROUP BY campaign_id
            """,
            {**p, "hold": _ATTACHMENT_HOLD + "%"},
        )
    }

    emailed = {
        r["campaign_id"]: r
        for r in _rows(
            conn,
            f"""
            WITH sent AS (
                SELECT d.campaign_id, d.lead_id, min(o.sent_at) AS first_sent
                  FROM {_DELIVERY} o
                  JOIN {_ENROLL} e ON e.id = o.enrollment_id
                  JOIN {_DEAL} d ON d.id = e.deal_id
                 WHERE d.campaign_id = ANY(%(ids)s) AND o.channel = 'gmail' AND o.status = 'sent'
                 GROUP BY d.campaign_id, d.lead_id
            )
            SELECT s.campaign_id, count(*) AS emailed,
                   count(*) FILTER (WHERE EXISTS (SELECT 1 FROM crm_message m
                                                   WHERE m.lead_id = s.lead_id AND m.source = 'gmail'
                                                     AND m.direction = 'inbound'
                                                     AND m.sent_at > s.first_sent)) AS replied
              FROM sent s GROUP BY s.campaign_id
            """,
            p,
        )
    }
    bounces = {
        r["campaign_id"]: r
        for r in _rows(
            conn,
            f"""
            SELECT n.campaign_id,
                   count(DISTINCT n.lead_id) FILTER (WHERE n.kind = 'hard') AS hard_bounced,
                   count(DISTINCT n.lead_id) FILTER (
                       WHERE n.kind = 'soft' AND NOT EXISTS (
                           SELECT 1 FROM {_NOTICE} h
                            WHERE h.campaign_id = n.campaign_id AND h.lead_id = n.lead_id
                              AND h.kind = 'hard')) AS delayed
              FROM {_NOTICE} n
              JOIN crm_lead l ON l.id = n.lead_id
             WHERE n.campaign_id = ANY(%(ids)s)
             GROUP BY n.campaign_id
            """,
            p,
        )
    }

    result = []
    for row in campaigns:
        cid = row["id"]
        li = linkedin.get(cid, {})
        invited, accepted = li.get("invited", 0), li.get("accepted", 0)
        replied = li.get("replied", 0)
        lk = lookup.get(cid, {})
        reached = lk.get("reached", 0)
        found, not_found, no_answer = lk.get("found", 0), lk.get("not_found", 0), lk.get("no_answer", 0)
        email = {
            "tracked": row["bound"],
            "reached": reached,
            "found": found,
            "found_pct": pct(found, reached),
            "not_found": not_found,
            "not_found_pct": pct(not_found, reached),
            "no_answer": no_answer,
            "no_answer_pct": pct(no_answer, reached),
            "emailed": None,
            "hard_bounced": None,
            "hard_bounced_pct": None,
            "delayed": None,
            "replied": None,
            "replied_pct": None,
            "held": lk.get("held", 0),
        }
        if row["bound"]:
            sent = emailed.get(cid, {}).get("emailed", 0)
            hard = bounces.get(cid, {}).get("hard_bounced", 0)
            email_replied = emailed.get(cid, {}).get("replied", 0)
            email.update(
                emailed=sent,
                hard_bounced=hard,
                hard_bounced_pct=pct(hard, sent),
                delayed=bounces.get(cid, {}).get("delayed", 0),
                replied=email_replied,
                replied_pct=pct(email_replied, sent),
            )
        result.append(
            {
                "id": cid,
                "name": row["name"],
                "sender": row["sender"],
                "status": row["status"],
                "version_bound": row["bound"],
                "linkedin": {
                    "invited": invited,
                    "accepted": accepted,
                    "accepted_pct": pct(accepted, invited),
                    "replied": replied,
                    "replied_pct": pct(replied, accepted),
                    "followups": followups.get(cid, []),
                },
                "email": email,
            }
        )
    return result


def campaign_detail(conn, campaign_id: int) -> dict | None:
    campaign = _rows(conn, "SELECT id, name FROM linkedin_campaign WHERE id = %(id)s", {"id": campaign_id})
    if not campaign:
        return None
    p = {"id": campaign_id}

    by_icp = _rows(
        conn,
        f"""
        SELECT e.audience_key AS audience,
               count(*) AS people,
               count(*) FILTER (WHERE d.invitation_sent_at IS NOT NULL) AS invited,
               count(*) FILTER (WHERE d.invitation_sent_at IS NOT NULL
                                  AND d.connected_at IS NOT NULL) AS accepted,
               count(*) FILTER (WHERE g.first_sent IS NOT NULL) AS emailed,
               count(*) FILTER (WHERE EXISTS (SELECT 1 FROM {_NOTICE} n
                                               WHERE n.campaign_id = d.campaign_id
                                                 AND n.lead_id = d.lead_id AND n.kind = 'hard')) AS hard_bounced,
               count(*) FILTER (WHERE g.first_sent IS NOT NULL
                                  AND EXISTS (SELECT 1 FROM crm_message m
                                               WHERE m.lead_id = d.lead_id AND m.source = 'gmail'
                                                 AND m.direction = 'inbound'
                                                 AND m.sent_at > g.first_sent)) AS email_replied
          FROM {_DEAL} d
          JOIN {_ENROLL} e ON e.deal_id = d.id
          LEFT JOIN (SELECT enrollment_id, min(sent_at) AS first_sent
                       FROM {_DELIVERY} WHERE channel = 'gmail' AND status = 'sent'
                      GROUP BY enrollment_id) g ON g.enrollment_id = e.id
         WHERE d.campaign_id = %(id)s
         GROUP BY e.audience_key
         ORDER BY e.audience_key
        """,
        p,
    )

    by_step = []
    for r in _rows(
        conn,
        f"""
        SELECT o.channel, o.step_index AS step,
               count(DISTINCT o.id) FILTER (WHERE o.status = 'sent') AS sent,
               count(DISTINCT o.id) FILTER (WHERE o.status = 'failed') AS failed,
               count(DISTINCT o.id) FILTER (WHERE o.status = 'unclear') AS unclear,
               count(DISTINCT n.lead_id) FILTER (WHERE n.kind = 'hard') AS hard_bounced
          FROM {_DELIVERY} o
          JOIN {_ENROLL} e ON e.id = o.enrollment_id
          JOIN {_DEAL} d ON d.id = e.deal_id
          LEFT JOIN {_NOTICE} n ON n.delivery_id = o.id AND n.campaign_id = d.campaign_id
         WHERE d.campaign_id = %(id)s
         GROUP BY o.channel, o.step_index
         ORDER BY o.channel, o.step_index
        """,
        p,
    ):
        step = {k: r[k] for k in ("channel", "step", "sent", "failed", "unclear")}
        if r["channel"] == "gmail":
            step["hard_bounced"] = r["hard_bounced"]
        by_step.append(step)

    by_variant = []
    for r in _rows(
        conn,
        f"""
        SELECT o.channel, o.step_index AS step, o.variant_key AS variant,
               count(DISTINCT o.id) FILTER (WHERE o.status = 'sent') AS sent,
               count(DISTINCT o.id) FILTER (WHERE o.status = 'sent'
                                              AND d.connected_at IS NOT NULL) AS accepted,
               count(DISTINCT n.lead_id) FILTER (WHERE n.kind = 'hard') AS hard_bounced
          FROM {_DELIVERY} o
          JOIN {_ENROLL} e ON e.id = o.enrollment_id
          JOIN {_DEAL} d ON d.id = e.deal_id
          LEFT JOIN {_NOTICE} n ON n.delivery_id = o.id AND n.campaign_id = d.campaign_id
         WHERE d.campaign_id = %(id)s
         GROUP BY o.channel, o.step_index, o.variant_key
         ORDER BY o.channel, o.step_index, o.variant_key
        """,
        p,
    ):
        variant = {k: r[k] for k in ("channel", "step", "variant", "sent")}
        if r["channel"] == "linkedin_connect":
            variant["accepted"] = r["accepted"]
        if r["channel"] == "gmail":
            variant["hard_bounced"] = r["hard_bounced"]
        by_variant.append(variant)

    bounced = []
    for r in _rows(
        conn,
        f"""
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
                          AND q.channel = 'gmail' AND q.status IN ('planned', 'queued')) AS later_step_queued
          FROM (SELECT DISTINCT ON (lead_id) *
                  FROM {_NOTICE}
                 WHERE campaign_id = %(id)s AND lead_id IS NOT NULL
                 ORDER BY lead_id, (kind = 'hard') DESC, received_at ASC, id ASC) n
          JOIN crm_lead l ON l.id = n.lead_id
          LEFT JOIN {_DELIVERY} o ON o.id = n.delivery_id
         ORDER BY n.received_at DESC, n.id DESC
        """,
        p,
    ):
        bounced.append(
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
        )

    return {
        "id": campaign[0]["id"],
        "name": campaign[0]["name"],
        "by_icp": by_icp,
        "by_step": by_step,
        "by_variant": by_variant,
        "bounced": bounced,
    }
