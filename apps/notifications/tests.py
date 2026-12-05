"""Tests for permission-aware, persistent email notification delivery."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.management import call_command
from django.db import transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import ROLE_SALES_MANAGER, ROLE_STAFF
from apps.crops.models import Crop
from apps.customers.models import Customer
from apps.sales.audit import record_financial_audit
from apps.sales.models import FinancialAuditLog, Order, OrderItem, Payment

from .models import NotificationDelivery
from .services import (
    ORDER_PERMISSIONS,
    PAYMENT_PERMISSIONS,
    _queue_due_date_reminders,
    _sales_summary_period,
    dispatch_notifications,
    eligible_recipients,
    run_scheduled_notifications,
)


class NotificationServiceTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.manager = self.make_user(
            "sales-manager",
            "sales-manager@example.test",
            ROLE_SALES_MANAGER,
        )
        self.staff = self.make_user(
            "read-only-staff",
            "read-only@example.test",
            ROLE_STAFF,
        )
        self.customer = Customer.objects.create(
            customer_name="Notification Customer",
            customer_phone="+255 700 111222",
        )
        self.crop = Crop.objects.create(
            crop_name="Notification crop",
            maturity_days=60,
            unit="kg",
        )

    def make_user(self, username, email, role, is_active=True):
        user = get_user_model().objects.create_user(
            username=username,
            email=email,
            password="test-password",
            is_active=is_active,
        )
        user.groups.add(Group.objects.get(name=role))
        return user

    def make_order(self, due_date=None, amount="100.00", order_date=date(2026, 3, 1)):
        order = Order.objects.create(
            customer=self.customer,
            order_date=order_date,
            payment_due_date=due_date,
        )
        OrderItem.objects.create(
            order=order,
            crop=self.crop,
            quantity=Decimal(amount),
            unit_price=Decimal("1.00"),
            unit="kg",
        )
        return order

    def create_audit_event(
        self,
        *,
        action,
        record_type,
        record_identifier,
        order,
        previous_values=None,
        new_values=None,
    ):
        return record_financial_audit(
            user=self.manager,
            action=action,
            record_type=record_type,
            record_identifier=record_identifier,
            description=f"{action.title()} {record_type}.",
            customer=self.customer,
            order=order,
            previous_values=previous_values,
            new_values=new_values,
        )

    def test_recipients_follow_permissions_email_validity_and_active_status(self):
        invalid_email = self.make_user(
            "invalid-email",
            "not-an-email",
            ROLE_SALES_MANAGER,
        )
        empty_email = self.make_user(
            "empty-email",
            "",
            ROLE_SALES_MANAGER,
        )
        inactive = self.make_user(
            "inactive-manager",
            "inactive@example.test",
            ROLE_SALES_MANAGER,
            is_active=False,
        )
        unrelated = get_user_model().objects.create_user(
            username="no-sales-permissions",
            email="unrelated@example.test",
            password="test-password",
        )

        order_recipients = set(eligible_recipients(ORDER_PERMISSIONS))
        payment_recipients = set(eligible_recipients(PAYMENT_PERMISSIONS))

        self.assertEqual(order_recipients, {self.manager, self.staff})
        self.assertEqual(payment_recipients, {self.manager})
        self.assertNotIn(invalid_email, order_recipients)
        self.assertNotIn(empty_email, payment_recipients)
        self.assertNotIn(inactive, payment_recipients)
        self.assertNotIn(unrelated, order_recipients)

    def test_all_order_and_payment_activity_events_are_permission_filtered(self):
        order = self.make_order()
        events = (
            (
                FinancialAuditLog.RECORD_ORDER,
                FinancialAuditLog.ACTION_CREATED,
                {},
                {
                    "customer_name": self.customer.customer_name,
                    "order_date": "2026-03-01",
                    "total_amount": "100.00",
                    "items": [{
                        "crop_name": self.crop.crop_name,
                        "quantity": "100.00",
                        "unit": "kg",
                        "unit_price": "1.00",
                        "line_total": "100.00",
                    }],
                },
            ),
            (
                FinancialAuditLog.RECORD_ORDER,
                FinancialAuditLog.ACTION_UPDATED,
                {"payment_due_date": None},
                {"payment_due_date": "2026-03-31"},
            ),
            (
                FinancialAuditLog.RECORD_ORDER,
                FinancialAuditLog.ACTION_DELETED,
                {"customer_name": self.customer.customer_name},
                None,
            ),
            (
                FinancialAuditLog.RECORD_PAYMENT,
                FinancialAuditLog.ACTION_CREATED,
                {},
                {"amount_paid": "20.00", "payment_date": "2026-03-02"},
            ),
            (
                FinancialAuditLog.RECORD_PAYMENT,
                FinancialAuditLog.ACTION_UPDATED,
                {"amount_paid": "20.00", "payment_date": "2026-03-02"},
                {"amount_paid": "30.00", "payment_date": "2026-03-03"},
            ),
            (
                FinancialAuditLog.RECORD_PAYMENT,
                FinancialAuditLog.ACTION_DELETED,
                {"amount_paid": "30.00", "payment_date": "2026-03-03"},
                None,
            ),
        )

        for index, (record_type, action, previous, new) in enumerate(events, start=1):
            with self.subTest(record_type=record_type, action=action):
                with self.captureOnCommitCallbacks(execute=True):
                    entry = self.create_audit_event(
                        action=action,
                        record_type=record_type,
                        record_identifier=str(index),
                        order=order,
                        previous_values=previous,
                        new_values=new,
                    )

                deliveries = NotificationDelivery.objects.filter(
                    event_key=f"financial-audit:{entry.pk}",
                    status=NotificationDelivery.SENT,
                )
                expected_recipients = (
                    {self.manager, self.staff}
                    if record_type == FinancialAuditLog.RECORD_ORDER
                    else {self.manager}
                )
                self.assertEqual(
                    set(deliveries.values_list("recipient_id", flat=True)),
                    {user.pk for user in expected_recipients},
                )

        self.assertEqual(len(mail.outbox), 9)
        self.assertFalse(
            NotificationDelivery.objects.filter(
                recipient=self.staff,
                event_type__startswith="payment_",
            ).exists()
        )
        manager_messages = [
            message for message in mail.outbox
            if message.to == [self.manager.email]
        ]
        self.assertTrue(any("TSh 30.00" in message.body for message in manager_messages))
        self.assertTrue(any("2 March 2026" in message.body for message in manager_messages))
        self.assertFalse(
            any("TSh 30.00" in message.body for message in mail.outbox
                if message.to == [self.staff.email])
        )

    def test_notification_enqueue_and_send_failure_do_not_abort_audit_transaction(self):
        order = self.make_order()
        with patch(
            "apps.notifications.services.EmailMessage.send",
            side_effect=OSError("mail service unavailable"),
        ):
            with self.captureOnCommitCallbacks(execute=True):
                entry = self.create_audit_event(
                    action=FinancialAuditLog.ACTION_CREATED,
                    record_type=FinancialAuditLog.RECORD_ORDER,
                    record_identifier=str(order.pk),
                    order=order,
                    new_values={"customer_name": self.customer.customer_name},
                )

        self.assertTrue(FinancialAuditLog.objects.filter(pk=entry.pk).exists())
        delivery = NotificationDelivery.objects.get(
            event_key=f"financial-audit:{entry.pk}",
            recipient=self.manager,
        )
        self.assertEqual(delivery.status, NotificationDelivery.FAILED)
        self.assertEqual(delivery.attempt_count, 1)
        self.assertIn("OSError", delivery.last_error)

    def test_failed_delivery_is_recorded_and_retried(self):
        delivery = NotificationDelivery.objects.create(
            event_key="retry-test",
            event_type="order_created",
            record_type="order",
            record_identifier="1",
            recipient=self.manager,
            recipient_identifier=str(self.manager.pk),
            recipient_email=self.manager.email,
            required_permissions=list(ORDER_PERMISSIONS),
            template_name="notifications/emails/financial_activity.txt",
            subject="Retry test",
            context={
                "event_type": "order_created",
                "action": "Created",
                "record_type": "order",
                "record_type_label": "Sales order",
                "record_identifier": "1",
                "order_identifier": "1",
                "customer_name": self.customer.customer_name,
                "previous_values": {},
                "new_values": {"order_date": "2026-03-01"},
            },
        )
        now = timezone.now() + timedelta(seconds=1)
        with patch(
            "apps.notifications.services.EmailMessage.send",
            side_effect=OSError("temporary provider failure"),
        ):
            failed = dispatch_notifications(now=now)

        delivery.refresh_from_db()
        self.assertEqual(failed["failed"], 1)
        self.assertEqual(delivery.status, NotificationDelivery.FAILED)
        self.assertGreater(delivery.next_attempt_at, now)

        NotificationDelivery.objects.filter(pk=delivery.pk).update(
            next_attempt_at=now - timedelta(seconds=1),
        )
        retried = dispatch_notifications(now=now)
        delivery.refresh_from_db()

        self.assertEqual(retried["sent"], 1)
        self.assertEqual(delivery.status, NotificationDelivery.SENT)
        self.assertEqual(delivery.attempt_count, 2)
        self.assertEqual(len(mail.outbox), 1)

    def test_transaction_rollback_discards_audit_notification_and_email(self):
        order = self.make_order()
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    self.create_audit_event(
                        action=FinancialAuditLog.ACTION_CREATED,
                        record_type=FinancialAuditLog.RECORD_ORDER,
                        record_identifier=str(order.pk),
                        order=order,
                        new_values={"customer_name": self.customer.customer_name},
                    )
                    raise RuntimeError("roll back sales operation")

        self.assertEqual(FinancialAuditLog.objects.count(), 0)
        self.assertEqual(NotificationDelivery.objects.count(), 0)
        self.assertEqual(mail.outbox, [])

    @override_settings(
        PAYMENT_DUE_REMINDER_LEAD_DAYS=3,
        PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS=7,
        SALES_SUMMARY_FREQUENCY="weekly",
    )
    def test_due_reminders_use_explicit_dates_balance_and_are_idempotent(self):
        today = date(2026, 3, 10)
        due_soon = self.make_order(due_date=today + timedelta(days=3))
        due_today = self.make_order(due_date=today)
        overdue = self.make_order(due_date=today - timedelta(days=7))
        overdue_twice = self.make_order(due_date=today - timedelta(days=14))
        no_due_date = self.make_order()
        paid = self.make_order(due_date=today + timedelta(days=3))
        Payment.objects.create(
            order=due_soon,
            amount_paid=Decimal("30.00"),
            payment_date=today - timedelta(days=1),
        )
        Payment.objects.create(
            order=overdue,
            amount_paid=Decimal("25.00"),
            payment_date=today - timedelta(days=8),
        )
        Payment.objects.create(
            order=paid,
            amount_paid=Decimal("100.00"),
            payment_date=today - timedelta(days=1),
        )

        first = run_scheduled_notifications(today)
        second = run_scheduled_notifications(today)

        reminders = NotificationDelivery.objects.filter(
            event_type="payment_due_reminder",
        )
        self.assertEqual(reminders.filter(status=NotificationDelivery.SENT).count(), 4)
        self.assertEqual(second["sent"], 0)
        self.assertEqual(reminders.count(), 4)
        self.assertEqual(
            set(reminders.values_list("record_identifier", flat=True)),
            {
                str(due_soon.pk),
                str(due_today.pk),
                str(overdue.pk),
                str(overdue_twice.pk),
            },
        )
        self.assertTrue(all(
            delivery.recipient_id == self.manager.pk
            for delivery in reminders
        ))
        reminder_messages = [
            message for message in mail.outbox
            if message.subject.startswith("Payment reminder:")
        ]
        self.assertEqual(len(reminder_messages), 4)
        self.assertTrue(any(
            "TSh 70.00" in message.body for message in reminder_messages
        ))
        self.assertNotIn(
            str(no_due_date.pk),
            set(reminders.values_list("record_identifier", flat=True)),
        )
        self.assertNotIn(
            str(paid.pk),
            set(reminders.values_list("record_identifier", flat=True)),
        )

    @override_settings(
        PAYMENT_DUE_REMINDER_LEAD_DAYS=3,
        PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS=7,
    )
    def test_due_date_change_skips_old_schedule_and_uses_updated_date(self):
        today = date(2026, 3, 10)
        order = self.make_order(due_date=today)

        self.assertEqual(_queue_due_date_reminders(today), 1)
        old_delivery = NotificationDelivery.objects.get(
            event_type="payment_due_reminder",
        )
        order.payment_due_date = today + timedelta(days=3)
        order.save(update_fields=("payment_due_date",))

        dispatch_notifications(now=timezone.now() + timedelta(seconds=1))
        old_delivery.refresh_from_db()
        self.assertEqual(old_delivery.status, NotificationDelivery.SKIPPED)
        self.assertEqual(mail.outbox, [])

        self.assertEqual(_queue_due_date_reminders(today), 1)
        dispatch_notifications(now=timezone.now() + timedelta(seconds=1))
        old_delivery.refresh_from_db()
        new_delivery = NotificationDelivery.objects.exclude(pk=old_delivery.pk).get()

        self.assertEqual(old_delivery.status, NotificationDelivery.SKIPPED)
        self.assertEqual(new_delivery.status, NotificationDelivery.SENT)
        self.assertIn("13 March 2026", mail.outbox[0].body)

    @override_settings(SALES_SUMMARY_FREQUENCY="weekly")
    def test_summary_reuses_period_calculations_and_hides_payment_data(self):
        order = self.make_order(
            due_date=date(2026, 12, 3),
            amount="100.00",
            order_date=date(2026, 12, 2),
        )
        Payment.objects.create(
            order=order,
            amount_paid=Decimal("25.00"),
            payment_date=date(2026, 12, 4),
        )

        result = run_scheduled_notifications(date(2026, 12, 7))
        second = run_scheduled_notifications(date(2026, 12, 8))

        self.assertEqual(result["sent"], 2)
        self.assertEqual(second["sent"], 0)
        self.assertEqual(
            NotificationDelivery.objects.filter(event_type="sales_summary").count(),
            2,
        )
        self.assertEqual(len(mail.outbox), 2)
        manager_body = next(
            message.body for message in mail.outbox
            if message.to == [self.manager.email]
        )
        staff_body = next(
            message.body for message in mail.outbox
            if message.to == [self.staff.email]
        )
        self.assertIn("Sales recorded by order date: TSh 100.00", manager_body)
        self.assertIn("Payments collected by payment date: TSh 25.00", manager_body)
        self.assertIn("Outstanding receivables at period end: TSh 75.00", manager_body)
        self.assertIn("Overdue receivables at period end: TSh 75.00", manager_body)
        self.assertIn("Sales recorded by order date: TSh 100.00", staff_body)
        self.assertNotIn("TSh 25.00", staff_body)
        self.assertNotIn("TSh 75.00", staff_body)
        self.assertIn("payment access", staff_body)

    def test_summary_period_supports_daily_weekly_and_monthly_ranges(self):
        daily = _sales_summary_period(date(2026, 3, 10), "daily")
        weekly = _sales_summary_period(date(2026, 3, 9), "weekly")
        monthly = _sales_summary_period(date(2026, 3, 1), "monthly")

        self.assertEqual((daily.start, daily.end), (date(2026, 3, 9), date(2026, 3, 9)))
        self.assertEqual((weekly.start, weekly.end), (date(2026, 3, 2), date(2026, 3, 8)))
        self.assertEqual((monthly.start, monthly.end), (date(2026, 2, 1), date(2026, 2, 28)))
        self.assertEqual(
            _sales_summary_period(date(2026, 3, 10), "weekly"),
            weekly,
        )
        self.assertEqual(
            _sales_summary_period(date(2026, 3, 10), "monthly"),
            monthly,
        )


@override_settings(CRON_SECRET="test-cron-secret")
class NotificationCronViewTests(TestCase):
    def test_cron_endpoint_requires_bearer_secret_and_runs_scheduler(self):
        url = reverse("dashboard:cron-daily-digest")
        self.assertEqual(Client().get(url).status_code, 403)

        with patch(
            "apps.dashboard.views.run_scheduled_notifications",
            return_value={"queued": 0, "attempted": 0, "sent": 0, "failed": 0, "skipped": 0},
        ) as run:
            response = Client().get(
                url,
                HTTP_AUTHORIZATION="Bearer test-cron-secret",
            )

        self.assertEqual(response.status_code, 200)
        run.assert_called_once_with()
