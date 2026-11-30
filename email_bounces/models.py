from django.db import models
from django.db.models import Q
from django.db.models.functions import Now


class BounceNotice(models.Model):
    """One stored delivery-failure notice, written with raw SQL by the dashboard."""

    KIND_CHOICES = [("hard", "Hard"), ("soft", "Soft")]
    REASON_CHOICES = [
        ("no_such_mailbox", "No such mailbox"),
        ("policy_block", "Policy block"),
        ("mail_loop", "Mail loop"),
        ("mailbox_full", "Mailbox full"),
        ("unreachable", "Unreachable"),
        ("other", "Other"),
    ]
    MATCH_RULE_CHOICES = [
        ("message_id", "Message ID"),
        ("thread", "Thread"),
        ("recipient", "Recipient"),
        ("lead_only", "Lead only"),
    ]

    mailbox = models.CharField(max_length=32)
    gmail_message_id = models.CharField(max_length=64)
    gmail_thread_id = models.CharField(max_length=64, db_default="")
    received_at = models.DateTimeField(db_index=True)
    recipient = models.CharField(max_length=320, db_index=True)
    kind = models.CharField(max_length=8, choices=KIND_CHOICES)
    status_code = models.CharField(max_length=16, db_default="")
    reason = models.CharField(max_length=24, choices=REASON_CHOICES)
    diagnostic = models.CharField(max_length=300, db_default="")
    original_message_id = models.CharField(max_length=998, db_default="")
    original_subject = models.CharField(max_length=300, db_default="")
    lead = models.ForeignKey(
        "crm.Lead",
        null=True,
        on_delete=models.SET_NULL,
        related_name="bounce_notices",
        db_constraint=False,
    )
    delivery = models.ForeignKey(
        "linkedin.OutboundDelivery",
        null=True,
        on_delete=models.SET_NULL,
        related_name="bounce_notices",
        db_constraint=False,
    )
    message = models.ForeignKey(
        "crm.Message",
        null=True,
        on_delete=models.SET_NULL,
        related_name="bounce_notices",
        db_constraint=False,
    )
    campaign = models.ForeignKey(
        "linkedin.Campaign",
        null=True,
        on_delete=models.SET_NULL,
        related_name="bounce_notices",
        db_constraint=False,
    )
    match_rule = models.CharField(max_length=16, choices=MATCH_RULE_CHOICES, db_default="")
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["mailbox", "gmail_message_id"],
                name="email_bounces_unique_mailbox_message",
            )
        ]
        indexes = [
            models.Index(fields=["campaign", "kind"]),
            models.Index(fields=["lead"]),
        ]


class BounceScan(models.Model):
    """One run of the mailbox bounce scan."""

    TRIGGER_CHOICES = [("button", "Button"), ("schedule", "Schedule")]

    mailbox = models.CharField(max_length=32)
    triggered_by = models.CharField(max_length=16, choices=TRIGGER_CHOICES)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True)
    listed = models.PositiveIntegerField(db_default=0)
    fetched = models.PositiveIntegerField(db_default=0)
    stored = models.PositiveIntegerField(db_default=0)
    matched = models.PositiveIntegerField(db_default=0)
    skipped = models.PositiveIntegerField(db_default=0)
    error = models.CharField(max_length=200, db_default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["mailbox"],
                condition=Q(finished_at__isnull=True),
                name="email_bounces_one_unfinished_scan",
            )
        ]
        indexes = [models.Index(fields=["mailbox", "-started_at"])]
