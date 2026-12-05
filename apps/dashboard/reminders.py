"""Compatibility helpers for the centralized daily notification service."""

from apps.notifications.services import (
    HARVEST_PERMISSIONS,
    PAYMENT_PERMISSIONS,
    eligible_recipients,
    preview_scheduled_notifications,
    run_scheduled_notifications,
)


def _recipients():
    """Yield authorized digest sections without relying on role names."""
    harvest_users = {
        user.pk: user for user in eligible_recipients(HARVEST_PERMISSIONS)
    }
    payment_users = {
        user.pk: user for user in eligible_recipients(PAYMENT_PERMISSIONS)
    }
    for user_id in sorted(harvest_users.keys() | payment_users.keys()):
        yield (
            harvest_users.get(user_id) or payment_users[user_id],
            user_id in harvest_users,
            user_id in payment_users,
        )


def build_digests(today=None):
    """Preview scheduled messages for the existing management command."""
    return preview_scheduled_notifications(today)


def send_daily_digests(today=None):
    """Run all scheduled notifications through the shared delivery service."""
    return run_scheduled_notifications(today)
