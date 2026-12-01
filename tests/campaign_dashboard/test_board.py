import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from campaign_dashboard import board as board_module
from campaign_dashboard.board import BoardFilters, build_board
from tests.campaign_dashboard import builders as b

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)  # 07:00 in Toronto
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
R = NOW - 3 * DAY  # inside every range
OLD = NOW - 40 * DAY  # inside the previous period of "Last 30 days"
TORONTO = ZoneInfo("America/Toronto")


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def board(pg, **filters):
    return build_board(pg, BoardFilters(**filters), NOW)


def day(ts):
    return ts.astimezone(TORONTO).date().isoformat()


def by_bucket(data, name):
    return dict(zip(data["series"]["buckets"], data["series"][name]))


def total(data, name):
    return sum(data["series"][name])


def stat(count, n):
    return {"count": count, "n": n, "rate": None if not n else round(100 * count / n, 1)}


def email_person(campaign, *, at=R, email="x@example.com", **kw):
    deal = b.person(campaign, email=email, **kw)
    b.created(b.enrich_email_task(deal, scheduled_at=at), at)
    return deal


def emailed(deal, *, at=R + HOUR, step=0, variant="v1"):
    return b.created(b.gmail_send(deal, step=step, variant=variant, sent_at=at), at)


# --- cohorts, periods and buckets -------------------------------------------------


def test_an_invite_before_the_range_is_out_of_the_funnel_but_its_acceptance_is_an_event(pg):
    c = b.campaign("cohort")
    old = b.person(c, invited_at=NOW - 40 * DAY, connected_at=NOW - 5 * DAY)
    new = b.person(c, invited_at=NOW - 3 * DAY, connected_at=NOW - 2 * DAY)
    b.inbound_linkedin(new, sent_at=NOW - DAY)
    b.inbound_linkedin(new, sent_at=NOW - DAY + HOUR)
    b.inbound_linkedin(old, sent_at=NOW - 4 * DAY)

    data = board(pg)

    assert data["funnels"]["linkedin"] == {"invited": 1, "accepted": 1, "replied": 1}
    assert total(data, "invites") == 1
    acceptances = by_bucket(data, "acceptances")
    assert acceptances[day(NOW - 5 * DAY)] == 1 and acceptances[day(NOW - 2 * DAY)] == 1
    assert total(data, "acceptances") == 2
    replies = by_bucket(data, "linkedin_replies")
    assert replies[day(NOW - DAY)] == 1 and replies[day(NOW - 4 * DAY)] == 1
    assert total(data, "linkedin_replies") == 2


def test_kpis_compare_with_the_previous_period_of_the_same_length(pg):
    c = b.campaign("prev")
    b.person(c, invited_at=NOW - 3 * DAY, connected_at=NOW - 2 * DAY)
    b.person(c, invited_at=NOW - 4 * DAY)
    b.person(c, invited_at=OLD, connected_at=OLD + DAY)
    b.person(c, invited_at=NOW - 80 * DAY)

    data = board(pg, date_range="30d")

    assert datetime.fromisoformat(data["filters"]["start"]) == datetime(2026, 10, 31, tzinfo=TORONTO)
    current, previous = data["kpis"]["current"], data["kpis"]["previous"]
    assert (current["invites"], current["acceptance_rate"]) == (2, 50.0)
    assert (previous["invites"], previous["acceptance_rate"]) == (1, 100.0)

    everything = board(pg, date_range="all")
    assert everything["kpis"]["previous"] is None
    assert everything["filters"]["start"] is None
    assert everything["kpis"]["current"]["invites"] == 4


def test_previous_period_has_the_same_real_length_across_the_dst_change(pg):
    now = utc(2026, 11, 10, 12)  # a 7-day range starts in EST, its previous period in EDT
    filters = build_board(pg, BoardFilters(date_range="7d"), now)["filters"]

    start = datetime.fromisoformat(filters["start"]).astimezone(timezone.utc)
    previous = datetime.fromisoformat(filters["previous_start"]).astimezone(timezone.utc)
    assert start == utc(2026, 11, 4, 5)
    assert (start - previous).total_seconds() == (now - start).total_seconds()


def test_the_previous_cohort_is_observed_only_until_the_range_starts(pg):
    c = b.campaign("bias")
    b.person(c, invited_at=OLD, connected_at=NOW - 2 * DAY)  # accepted only after the range began
    b.person(c, invited_at=OLD, connected_at=OLD + DAY)
    b.person(c, invited_at=R, connected_at=R + HOUR)
    replied_late = email_person(c, at=OLD, email="late@example.com")
    emailed(replied_late, at=OLD + HOUR)
    b.inbound_gmail(replied_late, sent_at=R)
    b.bounce(lead=replied_late.lead, campaign=c, kind="hard", received_at=R + HOUR)
    emailed(email_person(c, at=OLD, email="sentlate@example.com"), at=R)

    data = board(pg)

    previous, current = data["kpis"]["previous"], data["kpis"]["current"]
    assert (previous["invites"], previous["acceptance_rate"]) == (2, 50.0)
    assert (previous["people_emailed"], previous["email_reply_rate"], previous["hard_bounce_rate"]) == (1, 0.0, 0.0)
    assert (current["invites"], current["acceptance_rate"]) == (1, 100.0)


def test_old_deals_with_activity_inside_the_range_still_count_as_events(pg):
    long_ago = NOW - 200 * DAY  # long before the previous period of "Last 30 days"
    c = b.campaign("long-ago")
    replier = b.person(c, invited_at=long_ago, connected_at=long_ago + DAY)
    b.inbound_linkedin(replier, sent_at=R)
    late_email = b.person(c, email="late-first@example.com")
    b.created(b.enrich_email_task(late_email, scheduled_at=long_ago), long_ago)
    emailed(late_email, at=R)
    bouncer = email_person(c, at=long_ago, email="late-bounce@example.com")
    delivery = emailed(bouncer, at=long_ago + HOUR)
    b.bounce(lead=bouncer.lead, campaign=c, delivery=delivery, kind="hard", received_at=R)
    email_replier = email_person(c, at=long_ago, email="late-reply@example.com")
    emailed(email_replier, at=long_ago + HOUR)
    b.inbound_gmail(email_replier, sent_at=R)
    b.person(c, invited_at=long_ago)  # nothing since: not needed by any card

    data = board(pg)

    assert by_bucket(data, "linkedin_replies")[day(R)] == 1
    assert by_bucket(data, "people_emailed")[day(R)] == 1
    assert by_bucket(data, "emails_sent")[day(R)] == 1
    assert by_bucket(data, "hard_bounces")[day(R)] == 1
    assert by_bucket(data, "email_replies")[day(R)] == 1
    assert data["funnels"]["linkedin"]["invited"] == 0 and data["funnels"]["email"]["reached"] == 0


def test_daily_buckets_follow_toronto_days(pg):
    c = b.campaign("tz")
    b.person(c, invited_at=utc(2026, 11, 23, 4, 30))  # 22 Nov, 23:30 in Toronto: before the range
    b.person(c, invited_at=utc(2026, 11, 23, 5, 30))  # 23 Nov, 00:30 in Toronto
    b.person(c, invited_at=utc(2026, 11, 24, 3, 0))  # still 23 Nov in Toronto

    data = board(pg, date_range="7d")

    assert data["filters"]["bucket"] == "day"
    assert data["series"]["buckets"] == [f"2026-11-{d}" for d in range(23, 30)]
    assert by_bucket(data, "invites")["2026-11-23"] == 2
    assert total(data, "invites") == 2
    assert data["funnels"]["linkedin"]["invited"] == 2


def test_this_month_starts_at_local_midnight_on_the_first(pg):
    c = b.campaign("month")
    b.person(c, invited_at=utc(2026, 11, 1, 3, 30))  # 31 Oct, 23:30 in Toronto
    b.person(c, invited_at=utc(2026, 11, 1, 4, 30))  # 1 Nov, 00:30 in Toronto

    data = board(pg, date_range="month")

    assert data["series"]["buckets"][0] == "2026-11-01"
    assert len(data["series"]["buckets"]) == 29
    assert data["funnels"]["linkedin"]["invited"] == 1


def test_all_time_uses_weekly_buckets_from_the_first_event(pg):
    c = b.campaign("weeks")
    b.person(c, invited_at=utc(2026, 10, 6, 15))  # Tuesday; week of Monday 5 Oct
    b.person(c, invited_at=utc(2026, 10, 8, 15))
    b.person(c, invited_at=utc(2026, 11, 24, 15))  # week of Monday 23 Nov

    data = board(pg, date_range="all")

    assert data["filters"]["bucket"] == "week"
    buckets = data["series"]["buckets"]
    assert (buckets[0], buckets[-1], len(buckets)) == ("2026-10-05", "2026-11-23", 8)
    assert data["series"]["invites"] == [2, 0, 0, 0, 0, 0, 0, 1]


# --- email funnel ----------------------------------------------------------------


def test_email_funnel_counts_people(pg):
    c = b.campaign("email")
    hard = email_person(c, email="h@example.com")
    replier = email_person(c, email="r@example.com")
    plain = email_person(c, email="p@example.com")
    email_person(c, email="", providers_tried=["bettercontact"])
    email_person(c, email="")
    for deal in (hard, replier, plain):
        emailed(deal)
    emailed(replier, at=R + 5 * HOUR, step=1)
    for hours in (2, 3, 4):
        b.bounce(lead=hard.lead, campaign=c, kind="hard", received_at=R + hours * HOUR)
    b.bounce(lead=plain.lead, campaign=c, kind="soft", reason="mailbox_full", received_at=R + 2 * HOUR)
    b.inbound_gmail(replier, sent_at=R + 2 * HOUR)

    data = board(pg)

    assert data["funnels"]["email"] == {
        "reached": 5,
        "found": 3,
        "not_found": 1,
        "no_answer": 1,
        "emailed": 3,
        "hard_bounced": 1,
        "delivered": 2,
        "replied": 1,
    }
    current = data["kpis"]["current"]
    assert (current["people_emailed"], current["hard_bounce_rate"], current["email_reply_rate"]) == (3, 33.3, 33.3)
    assert total(data, "emails_sent") == 4
    assert total(data, "people_emailed") == 3
    assert by_bucket(data, "hard_bounces") == {**by_bucket(data, "hard_bounces"), day(R + 2 * HOUR): 1}
    assert total(data, "hard_bounces") == 1
    assert total(data, "email_replies") == 1
    assert data["bounce_reasons"] == [{"reason": "no_such_mailbox", "people": 1}]
    assert len(data["bounced"]["rows"]) == 2 and data["bounced"]["more"] == 0


def test_the_email_stage_starts_at_the_earliest_task_or_delivery(pg):
    c = b.campaign("stage")
    early = b.person(c, email="e@example.com")
    b.created(b.enrich_email_task(early, scheduled_at=OLD), OLD)
    emailed(early, at=R)
    late = b.person(c, email="l@example.com")
    emailed(late, at=R)

    data = board(pg)

    assert (data["funnels"]["email"]["reached"], data["funnels"]["email"]["emailed"]) == (1, 1)
    assert total(data, "emails_sent") == 2
    # "early" belongs to the previous cohort, but its first email went out after the range began
    assert data["kpis"]["previous"]["people_emailed"] == 0


def test_unbound_campaigns_are_left_out_of_later_email_steps(pg):
    unbound = b.campaign("unbound", bound=False)
    email_person(unbound, email="u@example.com", invited_at=R, connected_at=R + HOUR)
    bound = b.campaign("bound")
    emailed(email_person(bound, email="x@example.com", invited_at=R))

    data = board(pg)

    assert data["funnels"]["linkedin"]["invited"] == 2 and data["funnels"]["linkedin"]["accepted"] == 1
    email = data["funnels"]["email"]
    assert (email["reached"], email["found"], email["emailed"]) == (2, 2, 1)
    assert data["excluded_unbound"] == 1
    (row,) = [r for r in data["campaigns"] if r["id"] == unbound.id]
    assert row["version_bound"] is False and row["reached"] == 1
    for key in ("emailed", "hard_bounced", "hard_bounced_pct", "email_replied", "email_replied_pct"):
        assert row[key] is None


def test_unbound_campaigns_with_any_cohort_people_are_counted_as_excluded(pg):
    linkedin_only = b.campaign("unbound-linkedin", bound=False)
    b.person(linkedin_only, invited_at=R)
    legacy_email = b.campaign("unbound-email", bound=False)
    deal = b.person(legacy_email, email="legacy@example.com")
    b.created(b.gmail_followup_task(deal, scheduled_at=R), R)
    bound = b.campaign("bound-followup")
    bound_deal = b.person(bound, email="bound@example.com")
    b.created(b.gmail_followup_task(bound_deal, scheduled_at=R), R)

    data = board(pg)

    assert data["excluded_unbound"] == 2
    assert {r["name"] for r in data["campaigns"]} == {"unbound-linkedin", "unbound-email"}
    assert (data["funnels"]["email"]["reached"], data["funnels"]["email"]["found"]) == (1, 1)


def test_sent_deliveries_without_a_send_time_are_ignored(pg):
    from linkedin.models import OutboundDelivery

    c = b.campaign("nulltime")
    deal = email_person(c, email="n@example.com")
    delivery = emailed(deal)
    OutboundDelivery.objects.filter(pk=delivery.pk).update(sent_at=None)

    data = board(pg, date_range="all")

    assert total(data, "emails_sent") == 0 and total(data, "people_emailed") == 0
    assert data["funnels"]["email"]["emailed"] == 0
    assert data["breakdowns"]["step"] == [] and data["breakdowns"]["variant"] == []


def test_the_bounced_list_holds_bounces_received_in_the_range(pg):
    c = b.campaign("action-list")
    recent = email_person(c, at=OLD, email="recent@example.com")
    delivery = emailed(recent, at=OLD + HOUR)
    b.bounce(lead=recent.lead, campaign=c, delivery=delivery, recipient="recent@example.com", received_at=R)
    earlier = email_person(c, at=OLD, email="earlier@example.com")
    emailed(earlier, at=OLD + HOUR)
    b.bounce(lead=earlier.lead, campaign=c, recipient="earlier@example.com", received_at=OLD + 2 * HOUR)
    b.bounce(lead=earlier.lead, campaign=c, recipient="earlier@example.com", received_at=R)

    data = board(pg)

    assert [r["recipient"] for r in data["bounced"]["rows"]] == ["recent@example.com"]
    assert data["bounced"]["rows"][0]["received_day"] == day(R)
    assert data["bounce_reasons"] == []  # the reasons follow the email cohort, which began before the range
    everything = board(pg, date_range="all")["bounced"]["rows"]
    assert {r["recipient"] for r in everything} == {"recent@example.com", "earlier@example.com"}


def test_bounces_without_a_campaign_link_or_lead_are_never_counted(pg):
    c = b.campaign("unlinked")
    deal = email_person(c, email="x@example.com")
    emailed(deal)
    b.bounce(lead=deal.lead, kind="hard", match_rule="lead_only", received_at=R + 2 * HOUR)
    b.bounce(lead_id=987654321, campaign=c, kind="hard", match_rule="recipient", received_at=R + 2 * HOUR)

    data = board(pg)

    assert data["funnels"]["email"]["emailed"] == 1
    assert data["funnels"]["email"]["hard_bounced"] == 0
    assert total(data, "hard_bounces") == 0
    assert data["bounce_reasons"] == []
    assert data["bounced"] == {"rows": [], "more": 0}


def test_one_lead_in_two_campaigns_bounces_only_where_linked(pg):
    from crm.models import Deal
    from linkedin.enums import ProfileState
    from linkedin.models import CampaignMessageEnrollment

    first, second = b.campaign("first"), b.campaign("second")
    deal = email_person(first, email="both@example.com")
    other = Deal.objects.create(lead=deal.lead, campaign=second, state=ProfileState.QUALIFIED)
    CampaignMessageEnrollment.objects.create(
        deal=other, message_version=second.active_message_version, audience_key="aud-a", operator="Arian"
    )
    emailed(deal)
    emailed(other, at=R + 2 * HOUR)
    b.bounce(lead=deal.lead, campaign=first, kind="hard", received_at=R + 3 * HOUR)

    rows = {r["id"]: r for r in board(pg)["campaigns"]}

    assert (rows[first.id]["emailed"], rows[first.id]["hard_bounced"]) == (1, 1)
    assert (rows[second.id]["emailed"], rows[second.id]["hard_bounced"]) == (1, 0)


def test_campaign_rows_carry_when_outreach_started_and_last_went_out(pg):
    bound = b.campaign("bound")
    invited = b.person(bound, invited_at=NOW - 50 * DAY, connected_at=NOW - 45 * DAY)
    b.person(bound, invited_at=R)
    emailed(email_person(bound, at=R, email="late@example.com"), at=NOW - HOUR)
    b.linkedin_followup(invited, sent_at=NOW - 10 * DAY, status="failed")  # never went out
    older = b.campaign("older", bound=False)
    b.person(older, invited_at=R)
    b.action_log(older, "connect", at=NOW - 60 * DAY)
    b.action_log(older, "follow_up", at=NOW - 2 * DAY)
    b.action_log(older, "withdraw_invite", at=NOW - HOUR)  # a withdrawal is not outreach

    rows = {r["name"]: r for r in board(pg)["campaigns"]}

    assert (rows["bound"]["started_on"], rows["bound"]["last_sent_on"]) == (day(NOW - 50 * DAY), day(NOW - HOUR))
    assert (rows["older"]["started_on"], rows["older"]["last_sent_on"]) == (day(NOW - 60 * DAY), day(NOW - 2 * DAY))


def test_campaign_rows_carry_created_updated_and_people_left_to_contact(pg):
    camp = b.campaign("camp")
    b.dated(b.person(camp, invited_at=R), created=NOW - 20 * DAY, updated=NOW - 10 * DAY)
    b.dated(b.person(camp), created=NOW - 15 * DAY, updated=NOW - 15 * DAY)  # never contacted: left
    mailed = b.dated(email_person(camp, email="m@example.com"), created=NOW - 15 * DAY, updated=NOW - 15 * DAY)
    b.touched(emailed(mailed), NOW - 2 * DAY)  # emailed only, and its email is the latest change
    failed = b.dated(b.person(camp), created=NOW - 15 * DAY, updated=NOW - 15 * DAY)
    b.touched(b.gmail_send(failed, sent_at=NOW - 5 * DAY, status="failed"), NOW - 5 * DAY)  # may retry: left
    b.disqualified(b.dated(b.person(camp), created=NOW - 15 * DAY, updated=NOW - 15 * DAY))  # never to be contacted

    row = board(pg)["campaigns"][0]

    assert (row["people"], row["left_to_contact"]) == (5, 2)
    assert (row["created_on"], row["updated_on"]) == (day(NOW - 20 * DAY), day(NOW - 2 * DAY))


def test_the_people_left_filter_lists_every_matching_campaign(pg):
    started = b.campaign("started")
    b.person(started, invited_at=R)
    waiting = b.campaign("waiting", status="disabled")  # nothing in the range: listed only by the filter
    b.person(waiting)
    b.person(waiting, invited_at=NOW - 200 * DAY)
    b.campaign("empty")  # nobody to contact, and nobody contacted either

    def names(data):
        return {r["name"] for r in data["campaigns"]}, {o["name"] for o in data["filters"]["campaign_options"]}

    assert names(board(pg))[0] == {"started"}
    yes = board(pg, left="yes")
    assert names(yes) == ({"waiting"}, {"waiting"})
    assert (yes["campaigns"][0]["invited"], yes["campaigns"][0]["left_to_contact"]) == (0, 1)
    assert yes["filters"]["left"] == "yes"
    assert names(board(pg, left="no")) == ({"started"}, {"started"})


# --- filters ---------------------------------------------------------------------


@pytest.fixture
def three_campaigns(db):
    alpha = b.owned_by(b.campaign("alpha", status="active"), "ariantajbakh")
    bravo = b.owned_by(b.campaign("bravo", status="disabled"), "chukyjack")
    charlie = b.owned_by(b.campaign("charlie", status="finished"), "athenaaghdami")
    b.person(alpha, audience="aud-a", invited_at=R)
    accepted = b.person(alpha, audience="aud-b", invited_at=R, connected_at=R + HOUR)
    b.linkedin_connect(accepted, variant="c1", sent_at=R)
    bounced = email_person(bravo, audience="aud-a", invited_at=R, email="bb@example.com")
    delivery = emailed(bounced)
    b.bounce(lead=bounced.lead, campaign=bravo, delivery=delivery, kind="hard", received_at=R + 2 * HOUR)
    b.person(charlie, audience="aud-c", invited_at=R)
    return alpha, bravo, charlie


def summary(data):
    k, email = data["kpis"]["current"], data["funnels"]["email"]
    return {
        "invited": data["funnels"]["linkedin"]["invited"],
        "invites": total(data, "invites"),
        "campaigns": {r["name"] for r in data["campaigns"]},
        "senders": [r["sender"] for r in data["breakdowns"]["sender"]],
        "bounced": len(data["bounced"]["rows"]),
        "hard": total(data, "hard_bounces"),
        "kpis": (k["invites"], k["acceptance_rate"], k["people_emailed"], k["hard_bounce_rate"]),
        "email": (email["reached"], email["emailed"], email["hard_bounced"]),
        "emails_sent": total(data, "emails_sent"),
        "steps": sorted((r["channel"], r["step"]) for r in data["breakdowns"]["step"]),
        "variants": sorted((r["channel"], r["step"], r["variant"]) for r in data["breakdowns"]["variant"]),
        "reasons": [(r["reason"], r["people"]) for r in data["bounce_reasons"]],
    }


NOTHING = {
    "invited": 0, "invites": 0, "campaigns": set(), "senders": [], "bounced": 0, "hard": 0,
    "kpis": (0, None, 0, None), "email": (0, 0, 0), "emails_sent": 0, "steps": [], "variants": [], "reasons": [],
}
ARIAN = {
    **NOTHING, "invited": 2, "invites": 2, "campaigns": {"alpha"}, "senders": ["Arian"],
    "kpis": (2, 50.0, 0, None), "steps": [("linkedin_connect", 0)], "variants": [("linkedin_connect", 0, "c1")],
}
EDDY = {
    **NOTHING, "invited": 1, "invites": 1, "campaigns": {"bravo"}, "senders": ["Eddy"], "bounced": 1, "hard": 1,
    "kpis": (1, 0.0, 1, 100.0), "email": (1, 1, 1), "emails_sent": 1,
    "steps": [("gmail", 0)], "variants": [("gmail", 0, "v1")], "reasons": [("no_such_mailbox", 1)],
}


def test_each_filter_narrows_every_section(pg, three_campaigns):
    alpha, bravo, charlie = three_campaigns

    assert summary(board(pg)) == {
        **EDDY, "invited": 4, "invites": 4, "campaigns": {"alpha", "bravo", "charlie"},
        "senders": ["Arian", "Athena", "Eddy"], "kpis": (4, 25.0, 1, 100.0),
        "steps": [("gmail", 0), ("linkedin_connect", 0)],
        "variants": [("gmail", 0, "v1"), ("linkedin_connect", 0, "c1")],
    }
    assert summary(board(pg, sender="Arian")) == ARIAN
    assert summary(board(pg, sender="Eddy")) == EDDY
    assert summary(board(pg, status="active")) == ARIAN
    assert summary(board(pg, status="disabled")) == EDDY
    assert summary(board(pg, status="finished")) == {
        **NOTHING, "invited": 1, "invites": 1, "campaigns": {"charlie"}, "senders": ["Athena"], "kpis": (1, 0.0, 0, None),
    }
    assert summary(board(pg, campaign=alpha.id)) == ARIAN
    assert summary(board(pg, campaign=bravo.id)) == EDDY
    by_icp = board(pg, icp="aud-a")
    assert summary(by_icp) == {
        **EDDY, "invited": 2, "invites": 2, "campaigns": {"alpha", "bravo"},
        "senders": ["Arian", "Eddy"], "kpis": (2, 0.0, 1, 100.0),
    }
    assert [r["icp"] for r in by_icp["breakdowns"]["icp"]] == ["aud-a"]
    assert summary(board(pg, sender="Leili")) == NOTHING


def test_filter_options_follow_sender_and_status(pg, three_campaigns):
    alpha, bravo, charlie = three_campaigns

    everything = board(pg)["filters"]
    assert {o["name"] for o in everything["campaign_options"]} >= {"alpha", "bravo", "charlie"}
    assert everything["icp_options"] == ["aud-a", "aud-b", "aud-c"]

    eddy = board(pg, sender="Eddy", campaign=alpha.id)["filters"]
    assert [(o["id"], o["name"], o["sender"], o["status"]) for o in eddy["campaign_options"]] == [
        (bravo.id, "bravo", "Eddy", "disabled")
    ]
    assert eddy["icp_options"] == []
    assert board(pg, sender="Eddy")["filters"]["icp_options"] == ["aud-a"]
    assert [o["id"] for o in board(pg, status="active")["filters"]["campaign_options"]] == [alpha.id]


def test_icp_options_are_the_largest_thirty_plus_the_selected_key(pg):
    c = b.campaign("many-audiences")
    for _ in range(3):
        b.person(c, audience="zz-big", invited_at=R)
    for i in range(35):
        b.person(c, audience=f"aud-{i:02d}", invited_at=R)

    options = board(pg)["filters"]["icp_options"]
    assert options == ["zz-big"] + [f"aud-{i:02d}" for i in range(29)]
    selected = board(pg, icp="aud-34")["filters"]["icp_options"]
    assert len(selected) == 31 and selected[-1] == "aud-34"
    assert "nope" not in board(pg, icp="nope")["filters"]["icp_options"]


# --- breakdowns, bounces, empty ----------------------------------------------------


def test_breakdowns_by_icp_step_variant_and_sender(pg):
    c = b.owned_by(b.campaign("break"), "ariantajbakh")
    p1 = email_person(c, audience="aud-a", invited_at=R, connected_at=R + HOUR, email="1@example.com")
    p2 = email_person(c, audience="aud-b", invited_at=R, email="2@example.com")
    b.linkedin_connect(p1, variant="c1", sent_at=R)
    b.linkedin_connect(p2, variant="c2", sent_at=R)
    b.linkedin_followup(p1, step=0, variant="f1", sent_at=R + DAY)
    b.inbound_linkedin(p1, sent_at=R + 2 * DAY)
    emailed(p1, at=R + HOUR, step=0, variant="v1")
    emailed(p1, at=R + 2 * DAY, step=1, variant="v2")
    b.inbound_gmail(p1, sent_at=R + 2 * DAY + HOUR)
    bounced_delivery = emailed(p2, at=R + HOUR, step=0, variant="v2")
    b.bounce(lead=p2.lead, campaign=c, delivery=bounced_delivery, kind="hard", received_at=R + 2 * HOUR)

    breakdowns = board(pg)["breakdowns"]

    icp = {r["icp"]: r["metrics"] for r in breakdowns["icp"]}
    assert icp["aud-a"] == {
        "acceptance_rate": stat(1, 1), "linkedin_reply_rate": stat(1, 1),
        "hard_bounce_rate": stat(0, 1), "email_reply_rate": stat(1, 1),
    }
    assert icp["aud-b"] == {
        "acceptance_rate": stat(0, 1), "linkedin_reply_rate": stat(0, 0),
        "hard_bounce_rate": stat(1, 1), "email_reply_rate": stat(0, 1),
    }
    step = {(r["channel"], r["step"]): r["metrics"] for r in breakdowns["step"]}
    assert step[("linkedin_connect", 0)] == {
        "acceptance_rate": stat(1, 2), "linkedin_reply_rate": stat(0, 1),
        "hard_bounce_rate": None, "email_reply_rate": None,
    }
    assert step[("linkedin_followup", 0)] == {
        "acceptance_rate": None, "linkedin_reply_rate": stat(1, 1),
        "hard_bounce_rate": None, "email_reply_rate": None,
    }
    assert step[("gmail", 0)] == {
        "acceptance_rate": None, "linkedin_reply_rate": None,
        "hard_bounce_rate": stat(1, 2), "email_reply_rate": stat(0, 2),
    }
    assert step[("gmail", 1)]["email_reply_rate"] == stat(1, 1)
    variant = {(r["channel"], r["step"], r["variant"]): r["metrics"] for r in breakdowns["variant"]}
    assert variant[("linkedin_connect", 0, "c1")]["acceptance_rate"] == stat(1, 1)
    assert variant[("linkedin_connect", 0, "c2")]["acceptance_rate"] == stat(0, 1)
    assert variant[("gmail", 0, "v2")]["hard_bounce_rate"] == stat(1, 1)
    assert variant[("gmail", 0, "v1")]["hard_bounce_rate"] == stat(0, 1)
    (sender,) = breakdowns["sender"]
    assert sender["sender"] == "Arian"
    assert sender["metrics"]["acceptance_rate"] == stat(1, 2)
    assert sender["metrics"]["hard_bounce_rate"] == stat(1, 2)


def test_bounce_reasons_count_people_and_rank(pg):
    c = b.campaign("reasons")
    for i, reason in enumerate(["no_such_mailbox", "no_such_mailbox", "policy_block"]):
        deal = email_person(c, email=f"r{i}@example.com")
        emailed(deal)
        b.bounce(lead=deal.lead, campaign=c, kind="hard", reason=reason, received_at=R + 2 * HOUR)
        b.bounce(lead=deal.lead, campaign=c, kind="hard", reason=reason, received_at=R + 3 * HOUR)

    assert board(pg)["bounce_reasons"] == [
        {"reason": "no_such_mailbox", "people": 2},
        {"reason": "policy_block", "people": 1},
    ]


def test_bounced_list_is_newest_first_and_capped(pg):
    c = b.campaign("cap")
    for i in range(203):
        deal = email_person(c, email=f"cap{i}@example.com")
        delivery = emailed(deal)
        b.bounce(
            lead=deal.lead, campaign=c, delivery=delivery, kind="hard", recipient=f"cap{i}@example.com",
            status_code="5.1.1", match_rule="message_id", received_at=R + 2 * HOUR + i * timedelta(minutes=1),
        )

    bounced = board(pg)["bounced"]

    assert (len(bounced["rows"]), bounced["more"]) == (200, 3)
    first = bounced["rows"][0]
    assert first["recipient"] == "cap202@example.com"
    assert (first["kind"], first["reason"], first["status_code"], first["step"]) == ("hard", "no_such_mailbox", "5.1.1", 0)
    assert (first["matched_by"], first["emails_after_bounce"], first["later_step_queued"]) == ("message_id", 0, False)
    assert first["company"] == "Example Co"
    assert first["received_day"] == day(R + 2 * HOUR + 202 * timedelta(minutes=1))
    assert "received_at" not in first


def test_a_set_with_no_data_returns_zeros_and_null_rates(pg):
    from email_bounces.models import BounceScan

    BounceScan.objects.create(mailbox="arian_boundera", triggered_by="button", started_at=NOW, finished_at=NOW)

    data = board(pg)

    json.dumps(data)  # serialisable as is: dates are ISO strings
    assert data["funnels"]["linkedin"] == {"invited": 0, "accepted": 0, "replied": 0}
    assert set(data["funnels"]["email"].values()) == {0}
    assert data["kpis"]["current"] == {
        "invites": 0, "acceptance_rate": None, "linkedin_reply_rate": None,
        "people_emailed": 0, "hard_bounce_rate": None, "email_reply_rate": None,
    }
    assert data["kpis"]["previous"]["acceptance_rate"] is None
    assert len(data["series"]["buckets"]) == 30
    assert {v for name, values in data["series"].items() if name != "buckets" for v in values} == {0}
    assert data["campaigns"] == [] and data["bounce_reasons"] == []
    assert data["breakdowns"] == {"icp": [], "step": [], "variant": [], "sender": []}
    assert data["bounced"] == {"rows": [], "more": 0} and data["excluded_unbound"] == 0
    assert data["mailboxes"]["arian_boundera"]["finished_at"] == NOW.isoformat()
    assert board(pg, date_range="all")["series"]["buckets"] == []


class CountingConn:
    """Wraps a connection and counts every statement executed through its cursors."""

    def __init__(self, conn):
        self.conn, self.executed = conn, 0

    def cursor(self, *args, **kwargs):
        return CountingCursor(self, self.conn.cursor(*args, **kwargs))


class CountingCursor:
    def __init__(self, owner, cur):
        self.owner, self.cur = owner, cur

    def __enter__(self):
        self.cur.__enter__()
        return self

    def __exit__(self, *exc):
        return self.cur.__exit__(*exc)

    def execute(self, *args, **kwargs):
        self.owner.executed += 1
        return self.cur.execute(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self.cur, name)


def test_build_board_runs_a_fixed_number_of_queries(pg, three_campaigns):
    counts = []
    for filters in ({}, {"sender": "Leili"}, {"date_range": "all"}, {"icp": "aud-a"}):
        conn = CountingConn(pg)
        build_board(conn, BoardFilters(**filters), NOW)
        counts.append(conn.executed)
    assert counts == [board_module.QUERY_COUNT] * 4


# --- filter validation (no database) ---------------------------------------------


def test_filters_have_defaults():
    f = BoardFilters()
    assert (f.date_range, f.sender, f.status, f.campaign, f.icp) == ("30d", "all", "all", None, None)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"date_range": "14d"},
        {"sender": "Bob"},
        {"status": "paused"},
        {"left": "maybe"},
        {"campaign": 0},
        {"campaign": 10**9},
        {"icp": ""},
        {"icp": "x" * 161},
        {"icp": "bad\nkey"},
        {"icp": "has space"},
        {"icp": "a/b"},
        {"icp": "-leading"},
        {"icp": "caf\u00e9"},
        {"icp": "\u212a"},
    ],
)
def test_invalid_filters_are_rejected(kwargs):
    with pytest.raises(ValueError):
        BoardFilters(**kwargs)


@pytest.mark.parametrize("key", ["aud-a", "CSPs", "soc2-class-a.v1:x", "a" * 160])
def test_audience_keys_are_accepted(key):
    assert BoardFilters(icp=key).icp == key


def test_filters_from_a_query_string():
    f = BoardFilters.from_query(
        {"range": ["7d"], "sender": ["Eddy"], "status": ["active"], "campaign": ["50"], "icp": ["aud-a"], "left": ["yes"]}
    )
    assert f == BoardFilters(date_range="7d", sender="Eddy", status="active", campaign=50, icp="aud-a", left="yes")
    assert BoardFilters.from_query({"range": [""], "campaign": [""], "icp": [""], "left": [""]}) == BoardFilters()
    for bad in (
        {"campaign": ["abc"]}, {"campaign": ["١٢"]}, {"campaign": ["1234567890"]}, {"range": ["x"]}, {"left": ["x"]}
    ):
        with pytest.raises(ValueError):
            BoardFilters.from_query(bad)
