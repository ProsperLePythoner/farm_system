"""Permission-aware notification creation, delivery, retries, and scheduling."""

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F
from django.template.loader import render_to_string
from django.utils.formats import date_format
from django.utils import timezone

from apps.dashboard.services import harvest_section
from apps.sales.audit_presentation import present_audit_values
from apps.sales.models import FinancialAuditLog, Order
from apps.sales.reports import build_sales_report, reporting_period

from .models import NotificationDelivery

logger = logging.getLogger(__name__)

ORDER_PERMISSIONS = (
    "sales.view_order",
    "sales.view_orderitem",
    "customers.view_customer",
)
PAYMENT_PERMISSIONS = ORDER_PERMISSIONS + ("sales.view_payment",)
HARVEST_PERMISSIONS = (
    "crops.view_planting",
    "crops.view_crop",
    "crops.view_field",
    "harvests.view_harvest",
)


def _valid_email(address):
    if not address or not address.strip():
        return False
    try:
        validate_email(address.strip())
    except ValidationError:
        return False
    return True


def eligible_recipients(required_permissions):
    """Return active, permission-authorized users with valid email addresses."""
    User = get_user_model()
    users = (
        User.objects.filter(is_active=True)
        .exclude(email__isnull=True)
        .exclude(email="")
        .order_by("pk")
    )
    for user in users:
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


def _queue_audit_event(audit_entry):
    if audit_entry.record_type == FinancialAuditLog.RECORD_ORDER:
        required_permissions = ORDER_PERMISSIONS
        record_type_label = "Sales order"
        event_type = f"order_{audit_entry.action}"
        template_name = "notifications/emails/financial_activity.txt"
    elif audit_entry.record_type == FinancialAuditLog.RECORD_PAYMENT:
        required_permissions = PAYMENT_PERMISSIONS
        record_type_label = "Payment"
        event_type = f"payment_{audit_entry.action}"
        template_name = "notifications/emails/financial_activity.txt"
    else:
        return []

    snapshot = audit_entry.new_values or audit_entry.previous_values or {}
    customer_name = snapshot.get("customer_name", "")
    if not customer_name and audit_entry.customer_id:
        customer_name = audit_entry.customer.customer_name
    if not customer_name and audit_entry.customer_identifier:
        customer_name = f"Customer record #{audit_entry.customer_identifier}"
    action = audit_entry.get_action_display()
    subject = (
        f"{record_type_label} #{audit_entry.record_identifier} "
        f"{action.lower()}"
    )
    context = {
        "event_type": event_type,
        "action": action,
        "record_type": audit_entry.record_type,
        "record_type_label": record_type_label,
        "record_identifier": audit_entry.record_identifier,
        "order_identifier": audit_entry.order_identifier,
        "customer_name": customer_name or "Customer details unavailable",
        "previous_values": audit_entry.previous_values,
        "new_values": audit_entry.new_values,
    }

    delivery_ids = []
    for recipient in eligible_recipients(required_permissions):
        delivery, _created = _create_delivery(
            event_key=f"financial-audit:{audit_entry.pk}",
            event_type=event_type,
            recipient=recipient,
            required_permissions=required_permissions,
            template_name=template_name,
            subject=subject,
            context=context,
            record_type=audit_entry.record_type,
            record_identifier=audit_entry.record_identifier,
        )
        delivery_ids.append(delivery.pk)
    if delivery_ids:
        ids = tuple(delivery_ids)
        transaction.on_commit(
            lambda: dispatch_notifications(delivery_ids=ids),
            robust=True,
        )
    return delivery_ids


def queue_audit_notification(audit_entry):
    """Persist recipient deliveries without allowing email setup to abort a sale."""
    try:
        # A savepoint keeps a notification-queueing failure from breaking the
        # enclosing order/payment transaction.
        with transaction.atomic():
            return _queue_audit_event(audit_entry)
    except Exception:
        logger.exception(
            "Could not queue notification for financial audit entry id=%s",
            audit_entry.pk,
        )
        return []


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

    try:
        context = _prepare_context(delivery, now)
        if context is None:
            return _skip_delivery(
                delivery,
                "The order due date changed or the order is no longer outstanding.",
                now,
            )
        body = render_to_string(delivery.template_name, context).strip()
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
    for recipient in eligible_recipients(HARVEST_PERMISSIONS):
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


def _due_reminder_kind(due_date, today):
    days_until_due = (due_date - today).days
    lead_days = settings.PAYMENT_DUE_REMINDER_LEAD_DAYS
    if lead_days < 0:
        raise ValueError("PAYMENT_DUE_REMINDER_LEAD_DAYS cannot be negative.")
    if lead_days > 0 and days_until_due == lead_days:
        return f"before-{lead_days}-days", f"{lead_days} days before its payment due date"
    if days_until_due == 0:
        return "due-today", "due today"
    if days_until_due < 0:
        interval = settings.PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS
        if interval <= 0:
            raise ValueError("PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS must be positive.")
        days_overdue = abs(days_until_due)
        if days_overdue % interval == 0:
            return f"overdue-{days_overdue}-days", f"{days_overdue} days overdue"
    return None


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
    recipients = list(eligible_recipients(PAYMENT_PERMISSIONS))
    count = 0
    for order in queryset:
        kind = _due_reminder_kind(order.payment_due_date, today)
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

    recipients = list(eligible_recipients(ORDER_PERMISSIONS))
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


def run_scheduled_notifications(today=None):
    """Queue scheduled reminders/summaries, then retry ready deliveries."""
    if settings.PAYMENT_DUE_REMINDER_LEAD_DAYS < 0:
        raise ValueError("PAYMENT_DUE_REMINDER_LEAD_DAYS cannot be negative.")
    if settings.PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS < 1:
        raise ValueError("PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS must be positive.")
    today = today or timezone.localdate()
    queued = 0
    with transaction.atomic():
        queued += _queue_harvest_digest(today)
        queued += _queue_due_date_reminders(today)
        queued += _queue_sales_summary(today)
    delivery_result = dispatch_notifications()
    return {"queued": queued, **delivery_result}


def preview_scheduled_notifications(today=None):
    """Render a no-send preview for the existing send_reminders command."""
    today = today or timezone.localdate()
    previews = _preview_harvest_digest(today)
    previews.extend(_preview_due_date_reminders(today))
    previews.extend(_preview_sales_summary(today))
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
        for recipient in eligible_recipients(HARVEST_PERMISSIONS)
    ]


def _preview_due_date_reminders(today):
    orders = (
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
    recipients = list(eligible_recipients(PAYMENT_PERMISSIONS))
    previews = []
    for order in orders:
        kind = _due_reminder_kind(order.payment_due_date, today)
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
    for recipient in eligible_recipients(ORDER_PERMISSIONS):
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
