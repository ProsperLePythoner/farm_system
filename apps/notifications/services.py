"""Permission-aware notification creation, delivery, retries, and scheduling."""

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F, Q
from django.template.loader import render_to_string
from django.utils.formats import date_format
from django.utils import timezone

from apps.dashboard.services import harvest_section
from apps.sales.audit_presentation import present_audit_values
from apps.sales.models import FinancialAuditLog, Order
from apps.sales.reports import build_sales_report, reporting_period

from .categories import (  # noqa: F401  (re-exported: other modules import these from here)
    ALL,
    CATEGORY_BY_EVENT_TYPE,
    CATEGORY_BY_KEY,
    HARVEST_PERMISSIONS,
    ORDER_PERMISSIONS,
    PAYMENT_PERMISSIONS,
)
from .models import NotificationDelivery, NotificationOptOut

logger = logging.getLogger(__name__)


def _valid_email(address):
    if not address or not address.strip():
        return False
    try:
        validate_email(address.strip())
    except ValidationError:
        return False
    return True


def opted_out_user_ids(category):
    """Ids of users who switched this kind of email (or all email) off."""
    return set(
        NotificationOptOut.objects.filter(category__in=(category, ALL))
        .values_list("user_id", flat=True)
    )


def eligible_recipients(required_permissions, category=None):
    """Return active, permission-authorized users with valid email addresses.

    When ``category`` is given, people who opted out of it are left out.
    """
    opted_out = opted_out_user_ids(category) if category else set()
    User = get_user_model()
    users = (
        User.objects.filter(is_active=True)
        .exclude(email__isnull=True)
        .exclude(email="")
        .order_by("pk")
    )
    for user in users:
        if user.pk in opted_out:
            continue
        if not user.has_perms(required_permissions):
            continue
        if not _valid_email(user.email):
            logger.info(
                "Skipped notification recipient user_id=%s: no valid email address",
                user.pk,
            )
            continue
        yield user


def _create_delivery(
    *,
    event_key,
    event_type,
    recipient,
    required_permissions,
    template_name,
    subject,
    context,
    record_type="",
    record_identifier="",
):
    return NotificationDelivery.objects.get_or_create(
        event_key=event_key,
        recipient_identifier=str(recipient.pk),
        defaults={
            "event_type": event_type,
            "record_type": record_type,
            "record_identifier": str(record_identifier),
            "recipient": recipient,
            "recipient_email": recipient.email.strip(),
            "required_permissions": list(required_permissions),
            "template_name": template_name,
            "subject": subject,
            "context": context,
        },
    )


AUDIT_DIGEST_FIRST_RUN_HOURS = 24
AUDIT_DIGEST_MAX_ENTRIES = 100


def _audit_entry_context(entry):
    """JSON-safe description of one audit entry for the digest email."""
    snapshot = entry.new_values or entry.previous_values or {}
    customer_name = snapshot.get("customer_name", "")
    if not customer_name and entry.customer_id:
        customer_name = entry.customer.customer_name
    if not customer_name and entry.customer_identifier:
        customer_name = f"Customer record #{entry.customer_identifier}"
    return {
        "time": date_format(timezone.localtime(entry.created_at), "j M, H:i"),
        "action": entry.get_action_display(),
        "record_type": entry.record_type,
        "record_type_label": (
            "Payment" if entry.record_type == FinancialAuditLog.RECORD_PAYMENT
            else "Sales order"
        ),
        "record_identifier": entry.record_identifier,
        "order_identifier": entry.order_identifier,
        "customer_name": customer_name or "Customer details unavailable",
        "previous_values": entry.previous_values,
        "new_values": entry.new_values,
    }


def _pending_audit_entries(now):
    """Audit entries not yet covered by a previous audit digest.

    The newest digest remembers the last audit entry it covered, so a missed
    cron day is simply caught up on the next run. The very first run only looks
    back one day instead of emailing the whole history.
    """
    entries = FinancialAuditLog.objects.select_related("customer").order_by("pk")
    last = (
        NotificationDelivery.objects.filter(event_type="audit_digest")
        .order_by("-pk")
        .first()
    )
    if last is not None:
        entries = entries.filter(pk__gt=int(last.context.get("last_audit_id", 0)))
    else:
        entries = entries.filter(
            created_at__gte=now - timedelta(hours=AUDIT_DIGEST_FIRST_RUN_HOURS)
        )
    return list(entries)


def _audit_digest_plan(today, now):
    """List (recipient, include_payments, context) for the audit digest.

    People who can see orders but not payments get only the order changes.
    """
    entries = _pending_audit_entries(now)
    if not entries:
        return []
    last_audit_id = entries[-1].pk
    contexts = {}
    plan = []
    for recipient in eligible_recipients(ORDER_PERMISSIONS, "financial_activity"):
        include_payments = recipient.has_perms(PAYMENT_PERMISSIONS)
        if include_payments not in contexts:
            visible = [
                entry for entry in entries
                if include_payments or entry.record_type == FinancialAuditLog.RECORD_ORDER
            ]
            shown = visible[:AUDIT_DIGEST_MAX_ENTRIES]
            contexts[include_payments] = (
                {
                    "today": date_format(today, "j F Y"),
                    "entry_count": len(visible),
                    "more_count": len(visible) - len(shown),
                    "last_audit_id": last_audit_id,
                    "entries": [_audit_entry_context(entry) for entry in shown],
                }
                if visible
                else None
            )
        if contexts[include_payments] is not None:
            plan.append((recipient, include_payments, contexts[include_payments]))
    return plan


def _present_audit_digest_context(context):
    context = dict(context)
    entries = []
    for entry in context.get("entries", []):
        entry = dict(entry)
        entry["previous"] = present_audit_values(
            entry.pop("previous_values", None), entry.get("record_type")
        )
        entry["new"] = present_audit_values(
            entry.pop("new_values", None), entry.get("record_type")
        )
        entries.append(entry)
    context["entries"] = entries
    return context


def _audit_digest_subject(today):
    return f"Financial activity summary for {today.strftime('%d %b %Y')}"


def _queue_audit_digest(today, now=None):
    now = now or timezone.now()
    count = 0
    for recipient, include_payments, context in _audit_digest_plan(today, now):
        _delivery, created = _create_delivery(
            event_key=f"audit-digest:{context['last_audit_id']}",
            event_type="audit_digest",
            recipient=recipient,
            required_permissions=(
                PAYMENT_PERMISSIONS if include_payments else ORDER_PERMISSIONS
            ),
            template_name="notifications/emails/audit_digest.txt",
            subject=_audit_digest_subject(today),
            context=context,
            record_type="audit_digest",
            record_identifier=str(context["last_audit_id"]),
        )
        count += int(created)
    return count


def _preview_audit_digest(today):
    previews = []
    for recipient, _include_payments, context in _audit_digest_plan(
        today, timezone.now()
    ):
        body = render_to_string(
            "notifications/emails/audit_digest.txt",
            _present_audit_digest_context(context),
        ).strip()
        previews.append((recipient, _audit_digest_subject(today), body))
    return previews


def _skip_delivery(delivery, reason, now):
    NotificationDelivery.objects.filter(pk=delivery.pk).update(
        status=NotificationDelivery.SKIPPED,
        last_attempt_at=now,
        next_attempt_at=None,
        last_error=reason,
        updated_at=now,
    )
    return "skipped"


def _prepare_context(delivery, now):
    context = dict(delivery.context)
    if delivery.event_type in {
        "order_created",
        "order_updated",
        "order_deleted",
        "payment_created",
        "payment_updated",
        "payment_deleted",
    }:
        context["previous"] = present_audit_values(
            context.pop("previous_values", None),
            context.get("record_type"),
        )
        context["new"] = present_audit_values(
            context.pop("new_values", None),
            context.get("record_type"),
        )
        return context

    if delivery.event_type == "audit_digest":
        return _present_audit_digest_context(context)

    if delivery.event_type == "payment_due_reminder":
        order = (
            Order.objects.select_related("customer")
            .with_totals()
            .filter(pk=context["order_id"])
            .first()
        )
        if (
            not order
            or not order.payment_due_date
            or order.payment_due_date.isoformat() != context["payment_due_date"]
            or order.outstanding_balance <= 0
        ):
            return None
        context["customer_name"] = order.customer.customer_name
        context["outstanding_balance"] = str(order.outstanding_balance)
        context["due_date"] = date_format(order.payment_due_date, "j F Y")
        context["today"] = date_format(timezone.localdate(now), "j F Y")
    return context


def _retry_delay(attempt_count):
    base_seconds = max(settings.NOTIFICATION_RETRY_BASE_SECONDS, 1)
    maximum_seconds = 7 * 24 * 60 * 60
    return timedelta(seconds=min(base_seconds * (2 ** (attempt_count - 1)), maximum_seconds))


def _email_footer(recipient, event_type):
    """Plain-text footer: why this was sent and how to stop that kind of email."""
    category = CATEGORY_BY_KEY.get(CATEGORY_BY_EVENT_TYPE.get(event_type, ""))
    if category is None:
        return ""
    lines = [
        "",
        "",
        "--",
        f"You receive \"{category.label}\" emails because of your notification settings.",
    ]
    if settings.SITE_URL:
        from .unsubscribe import unsubscribe_url

        lines.append(f"Turn these off with one click: {unsubscribe_url(recipient, category.key)}")
    lines.append("You can also change this any time from the Preferences menu in the app.")
    return "\n".join(lines)


def _attempt_delivery(delivery_id, now):
    claimed = NotificationDelivery.objects.filter(
        pk=delivery_id,
        status__in=(NotificationDelivery.PENDING, NotificationDelivery.FAILED),
        next_attempt_at__lte=now,
        attempt_count__lt=settings.NOTIFICATION_MAX_ATTEMPTS,
    ).update(
        status=NotificationDelivery.SENDING,
        attempt_count=F("attempt_count") + 1,
        last_attempt_at=now,
        updated_at=now,
    )
    if not claimed:
        return None

    delivery = NotificationDelivery.objects.select_related("recipient").get(pk=delivery_id)
    recipient = delivery.recipient
    if not recipient or not recipient.is_active:
        return _skip_delivery(delivery, "Recipient account is no longer active.", now)
    if not recipient.has_perms(delivery.required_permissions):
        return _skip_delivery(delivery, "Recipient no longer has required permissions.", now)
    if not _valid_email(recipient.email):
        return _skip_delivery(delivery, "Recipient no longer has a valid email address.", now)
    category = CATEGORY_BY_EVENT_TYPE.get(delivery.event_type)
    if category and recipient.pk in opted_out_user_ids(category):
        return _skip_delivery(delivery, "Recipient opted out of this kind of email.", now)

    try:
        context = _prepare_context(delivery, now)
        if context is None:
            return _skip_delivery(
                delivery,
                "The order due date changed or the order is no longer outstanding.",
                now,
            )
        body = render_to_string(delivery.template_name, context).strip()
        body += _email_footer(recipient, delivery.event_type)
        message = EmailMessage(
            delivery.subject,
            body,
            settings.DEFAULT_FROM_EMAIL,
            [recipient.email.strip()],
        )
        sent_count = message.send(fail_silently=False)
        if sent_count != 1:
            raise RuntimeError("The email backend did not confirm delivery.")
    except Exception as exc:
        logger.exception("Notification delivery failed (delivery_id=%s)", delivery.pk)
        attempts = delivery.attempt_count
        retry_at = (
            now + _retry_delay(attempts)
            if attempts < settings.NOTIFICATION_MAX_ATTEMPTS
            else None
        )
        NotificationDelivery.objects.filter(pk=delivery.pk).update(
            status=NotificationDelivery.FAILED,
            recipient_email=recipient.email.strip(),
            next_attempt_at=retry_at,
            last_error=f"{type(exc).__name__}: {exc}"[:1000],
            updated_at=now,
        )
        if retry_at is None:
            # Out of retries: this email will never be sent. Log it loudly so it
            # shows up in the host's error logs and in the cron response.
            logger.error(
                "Notification permanently failed after %s attempts "
                "(delivery_id=%s, type=%s, recipient_id=%s)",
                attempts, delivery.pk, delivery.event_type, delivery.recipient_identifier,
            )
        return "failed"

    NotificationDelivery.objects.filter(pk=delivery.pk).update(
        status=NotificationDelivery.SENT,
        recipient_email=recipient.email.strip(),
        sent_at=now,
        next_attempt_at=None,
        last_error="",
        updated_at=now,
    )
    return "sent"


def dispatch_notifications(delivery_ids=None, now=None):
    """Attempt a bounded batch of due notifications and report delivery results."""
    if settings.NOTIFICATION_MAX_ATTEMPTS < 1:
        raise ValueError("NOTIFICATION_MAX_ATTEMPTS must be positive.")
    if settings.NOTIFICATION_RETRY_BASE_SECONDS < 1:
        raise ValueError("NOTIFICATION_RETRY_BASE_SECONDS must be positive.")
    if settings.NOTIFICATION_DELIVERY_BATCH_SIZE < 1:
        raise ValueError("NOTIFICATION_DELIVERY_BATCH_SIZE must be positive.")
    if settings.NOTIFICATION_STALE_ATTEMPT_MINUTES < 1:
        raise ValueError("NOTIFICATION_STALE_ATTEMPT_MINUTES must be positive.")
    now = now or timezone.now()
    stale_before = now - timedelta(
        minutes=settings.NOTIFICATION_STALE_ATTEMPT_MINUTES
    )
    NotificationDelivery.objects.filter(
        status=NotificationDelivery.SENDING,
        last_attempt_at__lte=stale_before,
    ).update(
        status=NotificationDelivery.FAILED,
        next_attempt_at=now,
        last_error="A previous delivery attempt did not finish.",
        updated_at=now,
    )

    queryset = NotificationDelivery.objects.filter(
        status__in=(NotificationDelivery.PENDING, NotificationDelivery.FAILED),
        next_attempt_at__lte=now,
        attempt_count__lt=settings.NOTIFICATION_MAX_ATTEMPTS,
    )
    if delivery_ids is not None:
        queryset = queryset.filter(pk__in=delivery_ids)
    ids = list(
        queryset.order_by("created_at", "pk").values_list("pk", flat=True)[
            :settings.NOTIFICATION_DELIVERY_BATCH_SIZE
        ]
    )
    result = {"attempted": 0, "sent": 0, "failed": 0, "skipped": 0}
    for delivery_id in ids:
        status = _attempt_delivery(delivery_id, now)
        if status:
            result["attempted"] += 1
            result[status] += 1
    return result


def _harvest_context(today):
    section = harvest_section(today)
    imminent = [item for item in section.soon if item.is_imminent]
    if not section.open and not imminent and not section.missed:
        return None

    def item_context(item):
        return {
            "crop": item.planting.crop.crop_name,
            "field": item.planting.field.field_name,
            "window_start": date_format(item.window_start, "j F"),
            "window_end": date_format(item.window_end, "j F"),
            "label": item.label,
        }

    return {
        "today": date_format(today, "j F Y"),
        "open": [item_context(item) for item in section.open],
        "imminent": [item_context(item) for item in imminent],
        "missed": [item_context(item) for item in section.missed],
    }


def _queue_harvest_digest(today):
    context = _harvest_context(today)
    if context is None:
        return 0
    count = 0
    for recipient in eligible_recipients(HARVEST_PERMISSIONS, "harvest_window"):
        _delivery, created = _create_delivery(
            event_key=f"harvest-digest:{today.isoformat()}",
            event_type="harvest_digest",
            recipient=recipient,
            required_permissions=HARVEST_PERMISSIONS,
            template_name="notifications/emails/harvest_digest.txt",
            subject=f"Farm briefing for {today.strftime('%d %b %Y')}",
            context=context,
            record_type="harvest",
            record_identifier=today.isoformat(),
        )
        count += int(created)
    return count


def _last_reminder_day(sent):
    """Days-overdue of the latest reminder already queued, or None if none was.

    The due-today reminder counts as day 0, so the usual cadence (due day, then
    every N days) is unchanged when the cron runs every day.
    """
    days = [int(key.split("-")[1]) for key in sent if key.startswith("overdue-")]
    if "due-today" in sent:
        days.append(0)
    return max(days) if days else None


def _due_reminder_kind(due_date, today, sent=frozenset()):
    """Decide which reminder (if any) an order needs today.

    ``sent`` holds the reminder keys already queued for this order and due
    date. Because decisions use what was already sent rather than exact day
    arithmetic, a skipped or delayed cron run is caught up on the next run
    instead of silently losing the reminder.
    """
    days_until_due = (due_date - today).days
    lead_days = settings.PAYMENT_DUE_REMINDER_LEAD_DAYS
    if lead_days < 0:
        raise ValueError("PAYMENT_DUE_REMINDER_LEAD_DAYS cannot be negative.")
    if days_until_due > 0:
        if lead_days > 0 and days_until_due <= lead_days:
            if days_until_due == lead_days:
                label = f"{lead_days} days before its payment due date"
            else:
                label = f"due in {days_until_due} day{'s' if days_until_due != 1 else ''}"
            return f"before-{lead_days}-days", label
        return None
    if days_until_due == 0:
        return "due-today", "due today"
    interval = settings.PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS
    if interval <= 0:
        raise ValueError("PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS must be positive.")
    days_overdue = -days_until_due
    last = _last_reminder_day(sent)
    if last is None or days_overdue - last >= interval:
        return (
            f"overdue-{days_overdue}-days",
            f"{days_overdue} day{'s' if days_overdue != 1 else ''} overdue",
        )
    return None


def _sent_reminder_keys(orders):
    """Map (order id, due date) -> reminder keys already queued for it."""
    sent = {}
    keys = NotificationDelivery.objects.filter(
        event_type="payment_due_reminder",
        record_identifier__in=[str(order.pk) for order in orders],
    ).values_list("event_key", flat=True).distinct()
    for event_key in keys:
        try:
            _prefix, order_id, due, reminder_key = event_key.split(":", 3)
        except ValueError:
            continue
        sent.setdefault((order_id, due), set()).add(reminder_key)
    return sent


def _queue_due_date_reminders(today):
    queryset = (
        Order.objects.with_outstanding_balance()
        .filter(
            payment_due_date__isnull=False,
            payment_due_date__lte=today + timedelta(
                days=max(settings.PAYMENT_DUE_REMINDER_LEAD_DAYS, 0)
            ),
        )
        .select_related("customer")
        .order_by("payment_due_date", "pk")
    )
    orders = list(queryset)
    already_sent = _sent_reminder_keys(orders)
    recipients = list(eligible_recipients(PAYMENT_PERMISSIONS, "payment_reminders"))
    count = 0
    for order in orders:
        kind = _due_reminder_kind(
            order.payment_due_date,
            today,
            already_sent.get((str(order.pk), order.payment_due_date.isoformat()), frozenset()),
        )
        if not kind:
            continue
        reminder_key, reminder_label = kind
        context = {
            "order_id": order.pk,
            "order_identifier": str(order.pk),
            "payment_due_date": order.payment_due_date.isoformat(),
            "reminder_label": reminder_label,
            "customer_name": order.customer.customer_name,
            "outstanding_balance": str(order.outstanding_balance),
        }
        for recipient in recipients:
            _delivery, created = _create_delivery(
                event_key=(
                    f"due-date:{order.pk}:{order.payment_due_date.isoformat()}:"
                    f"{reminder_key}"
                ),
                event_type="payment_due_reminder",
                recipient=recipient,
                required_permissions=PAYMENT_PERMISSIONS,
                template_name="notifications/emails/due_date_reminder.txt",
                subject=f"Payment reminder: order #{order.pk} is {reminder_label}",
                context=context,
                record_type="order",
                record_identifier=str(order.pk),
            )
            count += int(created)
    return count


def _sales_summary_period(today, frequency):
    if frequency == "daily":
        start = today - timedelta(days=1)
        end = start
    elif frequency == "weekly":
        current_week_start = today - timedelta(days=today.weekday())
        end = current_week_start - timedelta(days=1)
        start = end - timedelta(days=6)
    elif frequency == "monthly":
        end = today.replace(day=1) - timedelta(days=1)
        start = end.replace(day=1)
    else:
        raise ValueError(
            "SALES_SUMMARY_FREQUENCY must be daily, weekly, or monthly."
        )
    return reporting_period("custom", start, end)


def _queue_sales_summary(today):
    period = _sales_summary_period(today, settings.SALES_SUMMARY_FREQUENCY)
    if period is None:
        return 0

    recipients = list(eligible_recipients(ORDER_PERMISSIONS, "sales_summary"))
    reports = {}
    count = 0
    event_key = (
        f"sales-summary:{settings.SALES_SUMMARY_FREQUENCY}:"
        f"{period.start.isoformat()}:{period.end.isoformat()}"
    )
    for recipient in recipients:
        include_payments = recipient.has_perm("sales.view_payment")
        if include_payments not in reports:
            reports[include_payments] = build_sales_report(period, recipient)
        report = reports[include_payments]
        context = _sales_summary_context(report, include_payments, period.label)
        _delivery, created = _create_delivery(
            event_key=event_key,
            event_type="sales_summary",
            recipient=recipient,
            required_permissions=(
                PAYMENT_PERMISSIONS if include_payments else ORDER_PERMISSIONS
            ),
            template_name="notifications/emails/sales_summary.txt",
            subject=f"Sales summary: {period.label}",
            context=context,
            record_type="sales_summary",
            record_identifier=f"{period.start.isoformat()}:{period.end.isoformat()}",
        )
        count += int(created)
    return count


def _sales_summary_context(report, include_payments, period_label):
    return {
        "period_label": period_label,
        "sales_total": str(report.total_sales),
        "order_count": report.order_count,
        "includes_payment_details": include_payments,
        "collections_total": (
            str(report.collections_total)
            if include_payments and report.collections_total is not None
            else ""
        ),
        "outstanding_as_of_end": (
            str(report.outstanding_as_of_end)
            if include_payments and report.outstanding_as_of_end is not None
            else ""
        ),
        "overdue_as_of_end": (
            str(report.overdue_as_of_end)
            if include_payments and report.overdue_as_of_end is not None
            else ""
        ),
    }


def purge_old_deliveries(now=None):
    """Delete finished deliveries older than the retention period.

    Each record keeps customer names and amounts in its context, so finished
    ones are not kept forever. Pending or still-retrying deliveries are never
    purged, and neither is the newest financial digest (it remembers where the
    next digest should resume).
    """
    now = now or timezone.now()
    cutoff = now - timedelta(days=settings.NOTIFICATION_RETENTION_DAYS)
    finished = Q(
        status__in=(NotificationDelivery.SENT, NotificationDelivery.SKIPPED)
    ) | Q(
        status=NotificationDelivery.FAILED,
        attempt_count__gte=settings.NOTIFICATION_MAX_ATTEMPTS,
    )
    doomed = NotificationDelivery.objects.filter(finished, created_at__lt=cutoff)
    newest_digest = (
        NotificationDelivery.objects.filter(event_type="audit_digest")
        .order_by("-pk")
        .values_list("pk", flat=True)
        .first()
    )
    if newest_digest is not None:
        doomed = doomed.exclude(pk=newest_digest)
    deleted, _by_model = doomed.delete()
    return deleted


# Each scheduled category is queued on its own, so a problem in one (a bad
# setting, a template error, bad data) cannot stop the others from going out.
QUEUE_CATEGORIES = (
    ("harvest digest", lambda today: _queue_harvest_digest(today)),
    ("payment due reminders", lambda today: _queue_due_date_reminders(today)),
    ("sales summary", lambda today: _queue_sales_summary(today)),
    ("financial activity digest", lambda today: _queue_audit_digest(today)),
)


def run_scheduled_notifications(today=None):
    """Queue scheduled reminders/summaries, then retry ready deliveries.

    Returns the delivery counts plus ``queue_errors`` (category name -> error
    text for any category that could not be queued), ``permanently_failed``
    (deliveries that ran out of retries during this run) and ``purged``.
    """
    today = today or timezone.localdate()
    started = timezone.now()
    queued = 0
    queue_errors = {}
    for name, queue in QUEUE_CATEGORIES:
        try:
            # A savepoint per category: its failure rolls back only itself.
            with transaction.atomic():
                queued += queue(today)
        except Exception as exc:
            logger.exception("Could not queue %s", name)
            queue_errors[name] = f"{type(exc).__name__}: {exc}"
    delivery_result = dispatch_notifications()
    permanently_failed = NotificationDelivery.objects.filter(
        status=NotificationDelivery.FAILED,
        attempt_count__gte=settings.NOTIFICATION_MAX_ATTEMPTS,
        updated_at__gte=started,
    ).count()
    return {
        "queued": queued,
        "queue_errors": queue_errors,
        **delivery_result,
        "permanently_failed": permanently_failed,
        "purged": purge_old_deliveries(),
    }


def preview_scheduled_notifications(today=None):
    """Render a no-send preview for the existing send_reminders command."""
    today = today or timezone.localdate()
    previews = _preview_harvest_digest(today)
    previews.extend(_preview_due_date_reminders(today))
    previews.extend(_preview_sales_summary(today))
    previews.extend(_preview_audit_digest(today))
    return previews


def _preview_harvest_digest(today):
    context = _harvest_context(today)
    if context is None:
        return []
    subject = f"Farm briefing for {today.strftime('%d %b %Y')}"
    body = render_to_string(
        "notifications/emails/harvest_digest.txt",
        context,
    ).strip()
    return [
        (recipient, subject, body)
        for recipient in eligible_recipients(HARVEST_PERMISSIONS, "harvest_window")
    ]


def _preview_due_date_reminders(today):
    orders = list(
        Order.objects.with_outstanding_balance()
        .filter(
            payment_due_date__isnull=False,
            payment_due_date__lte=today + timedelta(
                days=max(settings.PAYMENT_DUE_REMINDER_LEAD_DAYS, 0)
            ),
        )
        .select_related("customer")
        .order_by("payment_due_date", "pk")
    )
    already_sent = _sent_reminder_keys(orders)
    recipients = list(eligible_recipients(PAYMENT_PERMISSIONS, "payment_reminders"))
    previews = []
    for order in orders:
        kind = _due_reminder_kind(
            order.payment_due_date,
            today,
            already_sent.get((str(order.pk), order.payment_due_date.isoformat()), frozenset()),
        )
        if not kind:
            continue
        _reminder_key, reminder_label = kind
        context = {
            "customer_name": order.customer.customer_name,
            "order_identifier": str(order.pk),
            "reminder_label": reminder_label,
            "due_date": date_format(order.payment_due_date, "j F Y"),
            "outstanding_balance": str(order.outstanding_balance),
        }
        subject = f"Payment reminder: order #{order.pk} is {reminder_label}"
        body = render_to_string(
            "notifications/emails/due_date_reminder.txt",
            context,
        ).strip()
        previews.extend((recipient, subject, body) for recipient in recipients)
    return previews


def _preview_sales_summary(today):
    period = _sales_summary_period(today, settings.SALES_SUMMARY_FREQUENCY)
    if period is None:
        return []
    reports = {}
    previews = []
    for recipient in eligible_recipients(ORDER_PERMISSIONS, "sales_summary"):
        include_payments = recipient.has_perm("sales.view_payment")
        if include_payments not in reports:
            reports[include_payments] = build_sales_report(period, recipient)
        context = _sales_summary_context(
            reports[include_payments],
            include_payments,
            period.label,
        )
        subject = f"Sales summary: {period.label}"
        body = render_to_string(
            "notifications/emails/sales_summary.txt",
            context,
        ).strip()
        previews.append((recipient, subject, body))
    return previews
