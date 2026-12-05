"""Persistent, idempotent email notification delivery records."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class NotificationDelivery(models.Model):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"
    STATUS_CHOICES = (
        (PENDING, "Pending"),
        (SENDING, "Sending"),
        (SENT, "Sent"),
        (FAILED, "Failed"),
        (SKIPPED, "Skipped"),
    )

    event_key = models.CharField(max_length=180)
    event_type = models.CharField(max_length=40)
    record_type = models.CharField(max_length=24, blank=True)
    record_identifier = models.CharField(max_length=64, blank=True)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notification_deliveries",
    )
    recipient_identifier = models.CharField(max_length=64)
    recipient_email = models.EmailField(max_length=254)
    required_permissions = models.JSONField(default=list)
    template_name = models.CharField(max_length=120)
    subject = models.CharField(max_length=255)
    context = models.JSONField(default=dict)
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=PENDING,
    )
    attempt_count = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(default=timezone.now, null=True, blank=True)
    last_error = models.TextField(blank=True)

    class Meta:
        ordering = ("created_at", "pk")
        constraints = (
            models.UniqueConstraint(
                fields=("event_key", "recipient_identifier"),
                name="notification_event_recipient_uniq",
            ),
        )
        indexes = (
            models.Index(
                fields=("status", "next_attempt_at"),
                name="notification_status_retry_idx",
            ),
            models.Index(
                fields=("record_type", "record_identifier"),
                name="notification_record_idx",
            ),
        )

    def __str__(self):
        return f"{self.event_type} to user {self.recipient_identifier} ({self.status})"
