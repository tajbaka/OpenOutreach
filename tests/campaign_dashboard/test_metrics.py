from datetime import datetime, timedelta, timezone

from campaign_dashboard import metrics
from tests.campaign_dashboard import builders as b

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
T0 = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def listed(conn, **overrides):
    args = dict(sender="all", status="all", days=None, now=NOW)
    args.update(overrides)
    return metrics.list_campaigns(conn, **args)


def row_for(conn, campaign, **overrides):
    (row,) = [r for r in listed(conn, **overrides) if r["id"] == campaign.id]
    return row


def test_linkedin_funnel(pg):
    c = b.campaign("funnel")
    deals = [b.person(c, invited_at=T0, connected_at=T0 + HOUR if i < 2 else None) for i in range(4)]
    b.inbound_linkedin(deals[0], sent_at=T0 + 2 * HOUR)
    b.inbound_linkedin(deals[1], sent_at=T0 - HOUR)
    b.linkedin_followup(deals[0], step=0, status="sent", sent_at=T0 + DAY)
    b.linkedin_followup(deals[1], step=0, status="failed", sent_at=T0 + DAY)
    b.linkedin_followup(deals[0], step=1, status="unclear", sent_at=T0 + DAY)

    li = row_for(pg, c)["linkedin"]

    assert (li["invited"], li["accepted"], li["accepted_pct"]) == (4, 2, 50.0)
    assert (li["replied"], li["replied_pct"]) == (1, 50.0)
    assert li["followups"] == [
        {"step": 0, "sent": 1, "failed": 1, "unclear": 0},
        {"step": 1, "sent": 0, "failed": 0, "unclear": 1},
    ]


def test_lookup_outcomes(pg):
    c = b.campaign("lookup")
    found_a = b.person(c, email="a@example.com")
    found_b = b.person(c, email="b@example.com")
    not_found = b.person(c, providers_tried=["bettercontact"])
    no_answer = b.person(c)
    via_delivery = b.person(c, email="c@example.com")
    b.person(c, email="never@example.com")
    for deal in (found_a, found_b, not_found, no_answer):
        b.enrich_email_task(deal, scheduled_at=T0)
    b.gmail_send(via_delivery, sent_at=T0, status="planned")

    email = row_for(pg, c)["email"]

    assert email["reached"] == 5
    assert (email["found"], email["found_pct"]) == (3, 60.0)
    assert (email["not_found"], email["not_found_pct"]) == (1, 20.0)
    assert (email["no_answer"], email["no_answer_pct"]) == (1, 20.0)


def test_emailed_bounced_replied_count_people(pg):
    c = b.campaign("people")
    hard, soft_only, replier = (b.person(c, email=f"p{i}@example.com") for i in range(3))
    for deal in (hard, soft_only, replier):
        b.gmail_send(deal, step=0, sent_at=T0)
        b.gmail_send(deal, step=1, sent_at=T0 + DAY)
    for hours in (1, 2, 3):
        b.bounce(lead=hard.lead, campaign=c, kind="hard", received_at=T0 + hours * HOUR)
    b.bounce(lead=hard.lead, campaign=c, kind="soft", received_at=T0 + 4 * HOUR)
    b.bounce(lead=soft_only.lead, campaign=c, kind="soft", reason="mailbox_full", received_at=T0 + HOUR)
    b.inbound_gmail(replier, sent_at=T0 + 2 * HOUR)

    email = row_for(pg, c)["email"]

    assert email["tracked"] is True
    assert email["emailed"] == 3
    assert (email["hard_bounced"], email["hard_bounced_pct"]) == (1, 33.3)
    assert email["delayed"] == 1
    assert (email["replied"], email["replied_pct"]) == (1, 33.3)


def test_bounce_without_campaign_link_is_not_counted(pg):
    c = b.campaign("unlinked")
    deal = b.person(c, email="x@example.com")
    b.gmail_send(deal, sent_at=T0)
    b.bounce(lead=deal.lead, kind="hard", match_rule="lead_only", received_at=T0 + HOUR)

    email = row_for(pg, c)["email"]

    assert email["emailed"] == 1
    assert email["hard_bounced"] == 0


def test_bounce_whose_lead_no_longer_exists_is_not_counted(pg):
    c = b.campaign("dangling")
    deal = b.person(c, email="d@example.com")
    b.gmail_send(deal, sent_at=T0)
    b.bounce(lead_id=987654321, campaign=c, kind="hard", match_rule="recipient", received_at=T0 + HOUR)

    email = row_for(pg, c)["email"]
    detail = metrics.campaign_detail(pg, c.id)

    assert (email["emailed"], email["hard_bounced"], email["delayed"]) == (1, 0, 0)
    assert detail["bounced"] == []
    assert [r["hard_bounced"] for r in detail["by_icp"]] == [0]


def test_one_lead_in_two_campaigns_bounce_counts_only_where_linked(pg):
    from crm.models import Deal
    from linkedin.enums import ProfileState
    from linkedin.models import CampaignMessageEnrollment

    first, second = b.campaign("first"), b.campaign("second")
    deal = b.person(first, email="both@example.com")
    other = Deal.objects.create(lead=deal.lead, campaign=second, state=ProfileState.QUALIFIED)
    CampaignMessageEnrollment.objects.create(
        deal=other, message_version=second.active_message_version, audience_key="aud-a", operator="Arian"
    )
    b.gmail_send(deal, sent_at=T0)
    b.gmail_send(other, sent_at=T0 + HOUR)
    b.bounce(lead=deal.lead, campaign=first, kind="hard", received_at=T0 + 2 * HOUR)

    linked, unlinked = row_for(pg, first)["email"], row_for(pg, second)["email"]

    assert (linked["emailed"], linked["hard_bounced"]) == (1, 1)
    assert (unlinked["emailed"], unlinked["hard_bounced"]) == (1, 0)


def test_held_counts_attachment_holds_only(pg):
    c = b.campaign("held")
    deal = b.person(c, email="h@example.com")
    other = b.person(c)
    b.gmail_followup_task(deal, scheduled_at=T0, error="Attachment hold: missing file")
    b.enrich_email_task(other, scheduled_at=T0, error="Email lookup found no usable address; email lane held")

    assert row_for(pg, c)["email"]["held"] == 1


def test_unbound_campaign_reports_untracked_email(pg):
    c = b.campaign("unbound", bound=False)
    deal = b.person(c, email="u@example.com", invited_at=T0, connected_at=T0 + HOUR)
    b.enrich_email_task(deal, scheduled_at=T0)

    row = row_for(pg, c)

    assert row["version_bound"] is False
    assert row["email"]["tracked"] is False
    for key in ("emailed", "hard_bounced", "hard_bounced_pct", "delayed", "replied", "replied_pct"):
        assert row["email"][key] is None
    assert (row["email"]["reached"], row["email"]["found"]) == (1, 1)
    assert (row["linkedin"]["invited"], row["linkedin"]["accepted"]) == (1, 1)


def test_empty_campaign_has_no_percentages(pg):
    c = b.campaign("empty")

    row = row_for(pg, c)

    assert row["version_bound"] is True
    li, email = row["linkedin"], row["email"]
    assert (li["invited"], li["accepted"], li["replied"], li["followups"]) == (0, 0, 0, [])
    assert li["accepted_pct"] is None and li["replied_pct"] is None
    for key in ("reached", "found", "not_found", "no_answer", "emailed", "hard_bounced", "delayed", "replied", "held"):
        assert email[key] == 0
    for key in ("found_pct", "not_found_pct", "no_answer_pct", "hard_bounced_pct", "replied_pct"):
        assert email[key] is None


def test_filters(pg):
    recent = b.owned_by(b.campaign("recent", status="active"), "ariantajbakh")
    old = b.owned_by(b.campaign("old", status="disabled"), "chukyjack")
    done = b.owned_by(b.campaign("done", status="finished"), "athenaaghdami")
    b.person(recent, invited_at=NOW - 10 * DAY)
    old_deal = b.person(old, invited_at=NOW - 100 * DAY)
    b.gmail_send(old_deal, sent_at=NOW - 100 * DAY)
    b.person(done, invited_at=NOW - 5 * DAY)
    ids = {recent.id: "recent", old.id: "old", done.id: "done"}

    def names(**kw):
        return {ids[r["id"]] for r in listed(pg, **kw) if r["id"] in ids}

    assert names() == {"recent", "old", "done"}
    assert names(sender="Arian") == {"recent"}
    assert names(sender="Eddy") == {"old"}
    assert names(sender="Athena") == {"done"}
    assert names(sender="Leili") == set()
    assert names(status="active") == {"recent"}
    assert names(status="disabled") == {"old"}
    assert names(status="finished") == {"done"}
    assert names(days=90) == {"recent", "done"}
    assert names(days=None) == {"recent", "old", "done"}


def test_unknown_sender_or_status_is_rejected(pg):
    import pytest

    with pytest.raises(ValueError):
        listed(pg, sender="Nobody")
    with pytest.raises(ValueError):
        listed(pg, status="paused")


def test_sender_is_shown_as_eddy_for_chuka(pg):
    c = b.owned_by(b.campaign("eddy"), "chukyjack")

    assert row_for(pg, c)["sender"] == "Eddy"


def test_campaigns_are_ordered_by_recent_activity(pg):
    older = b.campaign("older")
    newer = b.campaign("newer")
    b.person(older, invited_at=NOW - 20 * DAY)
    b.person(newer, invited_at=NOW - 2 * DAY)

    order = [r["id"] for r in listed(pg) if r["id"] in (older.id, newer.id)]

    assert order == [newer.id, older.id]


def _detail_campaign():
    c = b.campaign("detail")
    p1 = b.person(c, email="1@example.com", audience="aud-a", invited_at=T0, connected_at=T0 + HOUR)
    p2 = b.person(c, email="2@example.com", audience="aud-b", invited_at=T0)
    b.person(c, audience="aud-a")
    b.linkedin_connect(p1, sent_at=T0)
    b.linkedin_connect(p2, sent_at=T0)
    d1 = b.gmail_send(p1, step=0, variant="v1", sent_at=T0 + DAY)
    b.gmail_send(p1, step=1, variant="v2", sent_at=T0 + 2 * DAY)
    d2 = b.gmail_send(p2, step=0, variant="v2", sent_at=T0 + DAY)
    b.inbound_gmail(p1, sent_at=T0 + DAY + HOUR)
    b.bounce(lead=p2.lead, campaign=c, delivery=d2, match_rule="message_id", received_at=T0 + DAY + HOUR)
    return c, p1, p2, d1


def test_detail_breakdowns(pg):
    c, *_ = _detail_campaign()

    detail = metrics.campaign_detail(pg, c.id)

    assert (detail["id"], detail["name"]) == (c.id, "detail")
    assert detail["by_icp"] == [
        {"audience": "aud-a", "people": 2, "invited": 1, "accepted": 1, "emailed": 1,
         "hard_bounced": 0, "email_replied": 1},
        {"audience": "aud-b", "people": 1, "invited": 1, "accepted": 0, "emailed": 1,
         "hard_bounced": 1, "email_replied": 0},
    ]
    assert detail["by_step"] == [
        {"channel": "gmail", "step": 0, "sent": 2, "failed": 0, "unclear": 0, "hard_bounced": 1},
        {"channel": "gmail", "step": 1, "sent": 1, "failed": 0, "unclear": 0, "hard_bounced": 0},
        {"channel": "linkedin_connect", "step": 0, "sent": 2, "failed": 0, "unclear": 0},
    ]
    assert detail["by_variant"] == [
        {"channel": "gmail", "step": 0, "variant": "v1", "sent": 1, "hard_bounced": 0},
        {"channel": "gmail", "step": 0, "variant": "v2", "sent": 1, "hard_bounced": 1},
        {"channel": "gmail", "step": 1, "variant": "v2", "sent": 1, "hard_bounced": 0},
        {"channel": "linkedin_connect", "step": 0, "variant": "c1", "sent": 2, "accepted": 1},
    ]


def test_detail_bounced_list(pg):
    c = b.campaign("bounced")
    first = b.person(c, email="first@example.com")
    second = b.person(c, email="second@example.com")
    d0 = b.gmail_send(first, step=0, sent_at=T0)
    b.gmail_send(first, step=1, sent_at=T0 + 2 * HOUR)
    b.gmail_send(first, step=2, sent_at=T0 + 3 * DAY, status="queued")
    d_second = b.gmail_send(second, step=0, sent_at=T0)
    b.bounce(lead=first.lead, campaign=c, delivery=d0, match_rule="message_id", received_at=T0 + HOUR,
             recipient="first@example.com", status_code="5.1.1")
    b.bounce(lead=second.lead, campaign=c, delivery=d_second, match_rule="recipient", received_at=T0 + 5 * HOUR,
             recipient="second@example.com")

    bounced = metrics.campaign_detail(pg, c.id)["bounced"]

    assert [r["recipient"] for r in bounced] == ["second@example.com", "first@example.com"]
    row = bounced[1]
    assert row["name"] == f"{first.lead.first_name} {first.lead.last_name}"
    assert row["company"] == "Example Co"
    assert (row["kind"], row["reason"], row["status_code"]) == ("hard", "no_such_mailbox", "5.1.1")
    assert row["received_at"] == (T0 + HOUR).isoformat()
    assert (row["step"], row["matched_by"]) == (0, "message_id")
    assert (row["emails_after_bounce"], row["later_step_queued"]) == (1, True)
    assert (bounced[0]["emails_after_bounce"], bounced[0]["later_step_queued"]) == (0, False)


def test_detail_of_unknown_campaign_is_none(pg):
    assert metrics.campaign_detail(pg, 999999) is None


def test_pct():
    assert metrics.pct(1, 3) == 33.3
    assert metrics.pct(0, 5) == 0.0
    assert metrics.pct(2, 0) is None
