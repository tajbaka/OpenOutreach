"""Small ORM builders for dashboard tests. Addresses use example.com only."""

import hashlib
import itertools
import json

from crm.models import Deal, Lead, Message
from email_bounces.models import BounceNotice
from linkedin.enums import ProfileState
from linkedin.models import (
    ActionLog,
    Campaign,
    CampaignMessageEnrollment,
    LinkedInProfile,
    MessageProgram,
    MessageProgramVersion,
    OutboundDelivery,
    Task,
)
from tests.factories import UserFactory

_counter = itertools.count(1)


def _version(name):
    program = MessageProgram.objects.create(key=f"prog-{name}", name=f"Program {name}")
    payload = {"program_key": program.key, "program_name": program.name, "messages": []}
    encoded = json.dumps(payload, sort_keys=True).encode()
    return MessageProgramVersion.objects.create(
        program=program,
        version=1,
        schema_version=1,
        payload=payload,
        content_hash=hashlib.sha256(encoded).hexdigest(),
        published_by="reviewer@example.com",
    )


def campaign(name, *, owner="ariantajbakh", status="active", bound=True):
    user = UserFactory(username=f"{owner}-{next(_counter)}")
    return Campaign.objects.create(
        name=name,
        user=user,
        status=status,
        active_message_version=_version(name) if bound else None,
    )


def person(
    campaign,
    *,
    email="",
    providers_tried=(),
    invited_at=None,
    connected_at=None,
    audience="aud-a",
    operator="Arian",
):
    n = next(_counter)
    lead = Lead.objects.create(
        first_name="Pat",
        last_name=f"Person{n}",
        company_name="Example Co",
        linkedin_url=f"https://www.linkedin.com/in/person-{n}/",
        public_identifier=f"person-{n}",
        email=email,
        email_providers_tried=list(providers_tried),
    )
    deal = Deal.objects.create(
        lead=lead,
        campaign=campaign,
        state=ProfileState.CONNECTED if connected_at else ProfileState.QUALIFIED,
        connected_at=connected_at,
        invitation_sent_at=invited_at,
    )
    if campaign.active_message_version_id:
        CampaignMessageEnrollment.objects.create(
            deal=deal,
            message_version=campaign.active_message_version,
            audience_key=audience,
            operator=operator,
        )
    return deal


def gmail_send(
    deal,
    *,
    step=0,
    variant="v1",
    sent_at,
    status="sent",
    mailbox="arian_boundera",
    thread="t1",
    rfc_id="",
):
    enrollment = deal.message_enrollment
    n = next(_counter)
    delivery = OutboundDelivery.objects.create(
        enrollment=enrollment,
        channel=OutboundDelivery.Channel.GMAIL,
        step_key=f"email-{step + 1}",
        step_index=step,
        variant_key=variant,
        operator=enrollment.operator,
        scheduled_at=sent_at,
        frozen_subject="Subject",
        frozen_body="Body",
        render_hash=f"{n:064x}",
        status=status,
        sent_at=sent_at if status == "sent" else None,
    )
    if status == "sent":
        Message.objects.create(
            lead=deal.lead,
            source=Message.Source.GMAIL,
            external_id=f"{mailbox}:g{n}",
            direction=Message.Direction.OUTBOUND,
            sender=enrollment.operator,
            body="Body",
            sent_at=sent_at,
            thread_external_id=f"{mailbox}:{thread}",
            raw={"rfc_message_id": rfc_id, "delivery_id": delivery.id, "enrollment_id": enrollment.id},
        )
    return delivery


def bounce(mailbox="arian_boundera", **fields):
    n = next(_counter)
    values = dict(
        gmail_message_id=f"bounce-{n}",
        received_at="2026-11-20T15:00:00Z",
        recipient="pat@example.com",
        kind="hard",
        reason="no_such_mailbox",
    )
    values.update(fields)
    return BounceNotice.objects.create(mailbox=mailbox, **values)


def created(obj, when):
    """Backdate an auto_now_add creation time (Task and OutboundDelivery set it on save)."""
    type(obj).objects.filter(pk=obj.pk).update(created_at=when)
    return obj


def dated(deal, *, created, updated):
    """Backdate a deal's creation and last change (update_date is auto_now on save)."""
    Deal.objects.filter(pk=deal.pk).update(creation_date=created, update_date=updated)
    return deal


def touched(delivery, when):
    """Backdate a delivery's last change (updated_at is auto_now on save)."""
    OutboundDelivery.objects.filter(pk=delivery.pk).update(updated_at=when)
    return delivery


def disqualified(deal):
    Lead.objects.filter(pk=deal.lead_id).update(disqualified=True)
    return deal


def action_log(campaign, action_type, *, at):
    """A LinkedIn action the daemon logged for this campaign (older campaigns have no deliveries)."""
    profile, _ = LinkedInProfile.objects.get_or_create(
        user=campaign.user, defaults={"linkedin_username": campaign.user.username, "linkedin_password": "x"}
    )
    log = ActionLog.objects.create(linkedin_profile=profile, campaign=campaign, action_type=action_type)
    return created(log, at)


def owned_by(campaign, username):
    """Give the campaign's owner an exact username (the default one carries a unique suffix)."""
    campaign.user.username = username
    campaign.user.save(update_fields=["username"])
    return campaign


def message(deal, *, source, direction, sent_at):
    n = next(_counter)
    return Message.objects.create(
        lead=deal.lead,
        source=source,
        external_id=f"m{n}",
        direction=direction,
        sender="Someone",
        body="Body",
        sent_at=sent_at,
    )


def inbound_linkedin(deal, *, sent_at):
    return message(deal, source=Message.Source.LINKEDIN, direction=Message.Direction.INBOUND, sent_at=sent_at)


def inbound_gmail(deal, *, sent_at):
    return message(deal, source=Message.Source.GMAIL, direction=Message.Direction.INBOUND, sent_at=sent_at)


def task(deal, task_type, *, status="pending", error="", scheduled_at):
    return Task.objects.create(
        task_type=task_type,
        status=status,
        scheduled_at=scheduled_at,
        payload={"deal_id": deal.id, "lead_id": deal.lead_id, "operator": "Arian", "step_index": 0},
        error=error,
    )


def enrich_email_task(deal, *, scheduled_at, status="pending", error=""):
    return task(deal, Task.TaskType.ENRICH_EMAIL, status=status, error=error, scheduled_at=scheduled_at)


def gmail_followup_task(deal, *, scheduled_at, status="pending", error=""):
    return task(deal, Task.TaskType.GMAIL_FOLLOW_UP, status=status, error=error, scheduled_at=scheduled_at)


def delivery(deal, channel, *, step=0, variant="v1", status="sent", sent_at):
    """A LinkedIn (or any non-Gmail) delivery row; it records no Message."""
    enrollment = deal.message_enrollment
    n = next(_counter)
    return OutboundDelivery.objects.create(
        enrollment=enrollment,
        channel=channel,
        step_key=f"{channel}-{step + 1}",
        step_index=step,
        variant_key=variant,
        operator=enrollment.operator,
        scheduled_at=sent_at,
        frozen_body="Body",
        render_hash=f"{n:064x}",
        status=status,
        sent_at=sent_at if status == "sent" else None,
    )


def linkedin_connect(deal, *, variant="c1", status="sent", sent_at):
    return delivery(deal, OutboundDelivery.Channel.LINKEDIN_CONNECT, variant=variant, status=status, sent_at=sent_at)


def linkedin_followup(deal, *, step=0, variant="f1", status="sent", sent_at):
    return delivery(
        deal, OutboundDelivery.Channel.LINKEDIN_FOLLOWUP, step=step, variant=variant, status=status, sent_at=sent_at
    )
