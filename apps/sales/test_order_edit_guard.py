"""Tests for audit finding 2 (order edits below the amount paid) and the audit digest email."""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.crops.models import Crop, Field, Planting
from apps.customers.models import Customer
from apps.harvests.models import Harvest
from apps.notifications.services import run_scheduled_notifications

from .models import FinancialAuditLog, Order, OrderItem, Payment


class SalesEditAndDigestBase(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.admin = get_user_model().objects.create_superuser(
            username="guard-admin",
            email="guard-admin@example.test",
            password="test-password",
        )
        self.client.force_login(self.admin)
        self.customer = Customer.objects.create(
            customer_name="Mama's & Sons",
            customer_phone="+255 700 111222",
        )
        field = Field.objects.create(field_name="Guard field", field_size=Decimal("1.00"))
        self.crop = Crop.objects.create(crop_name="Guard crop", maturity_days=60, unit="kg")
        planting = Planting.objects.create(
            crop=self.crop,
            field=field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("20.00"),
            planting_date=date(2026, 1, 1),
        )
        self.harvest = Harvest.objects.create(
            planting=planting,
            harvesting_date=date(2026, 2, 1),
            quantity_harvested=Decimal("100.00"),
            unit="kg",
        )

    def form_data(self, quantity="2.00", unit_price="50.00", **extra):
        data = {
            "customer": str(self.customer.pk),
            "order_date": "2026-03-01",
            "payment_due_date": "2026-03-31",
            "notes": "",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-harvest": str(self.harvest.pk),
            "items-0-quantity": quantity,
            "items-0-unit_price": unit_price,
        }
        data.update(extra)
        return data

    def make_order(self):
        order = Order.objects.create(
            customer=self.customer,
            order_date=date(2026, 3, 1),
            payment_due_date=date(2026, 3, 31),
        )
        item = OrderItem.objects.create(
            order=order,
            crop=self.crop,
            harvest=self.harvest,
            quantity=Decimal("2.00"),
            unit_price=Decimal("50.00"),
            unit="kg",
        )
        return order, item

    def edit_order(self, order, item, quantity, unit_price):
        return self.client.post(
            reverse("sales:order-update", args=[order.pk]),
            self.form_data(
                quantity=quantity,
                unit_price=unit_price,
                **{
                    "items-INITIAL_FORMS": "1",
                    "items-0-id": str(item.pk),
                },
            ),
        )


class OrderEditBelowPaidTests(SalesEditAndDigestBase):
    def test_edit_that_drops_total_below_amount_paid_is_rejected(self):
        order, item = self.make_order()  # total 100
        Payment.objects.create(order=order, amount_paid=Decimal("60"), payment_date=date(2026, 3, 5))

        response = self.edit_order(order, item, quantity="1.00", unit_price="50.00")  # total 50

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already paid")
        item.refresh_from_db()
        self.assertEqual(item.quantity, Decimal("2.00"))
        self.assertFalse(
            FinancialAuditLog.objects.filter(action=FinancialAuditLog.ACTION_UPDATED).exists()
        )

    def test_edit_that_keeps_total_at_or_above_amount_paid_is_allowed(self):
        order, item = self.make_order()
        Payment.objects.create(order=order, amount_paid=Decimal("60"), payment_date=date(2026, 3, 5))

        response = self.edit_order(order, item, quantity="1.00", unit_price="62.50")  # total 63

        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.quantity, Decimal("1.00"))
        # The audit entry must record the real new total, not a stale cached one.
        entry = FinancialAuditLog.objects.get(
            action=FinancialAuditLog.ACTION_UPDATED,
            record_type=FinancialAuditLog.RECORD_ORDER,
        )
        self.assertEqual(entry.previous_values["total_amount"], "100.00")
        self.assertEqual(entry.new_values["total_amount"], "63.00")

    def test_unpaid_order_can_still_be_lowered(self):
        order, item = self.make_order()

        response = self.edit_order(order, item, quantity="1.00", unit_price="50.00")

        self.assertEqual(response.status_code, 302)


class AuditDigestEmailTests(SalesEditAndDigestBase):
    def digests(self):
        return [m for m in mail.outbox if m.subject.startswith("Financial activity summary")]

    def test_saving_an_order_sends_no_email_immediately(self):
        response = self.client.post(reverse("sales:order-create"), self.form_data())

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(mail.outbox, [])

    def test_daily_run_sends_one_separate_audit_email_and_only_once(self):
        self.client.post(reverse("sales:order-create"), self.form_data())
        order = Order.objects.get()
        self.client.post(
            reverse("sales:payment-create", args=[order.pk]),
            {"amount_paid": "50.00", "payment_date": "2026-03-10"},
        )
        self.assertEqual(mail.outbox, [])

        run_scheduled_notifications()

        digests = self.digests()
        self.assertEqual(len(digests), 1)
        self.assertEqual(digests[0].to, ["guard-admin@example.test"])
        self.assertIn("Mama's & Sons", digests[0].body)  # not HTML-escaped
        self.assertIn("Payment", digests[0].body)

        run_scheduled_notifications()
        self.assertEqual(len(self.digests()), 1)

    def test_nothing_new_means_no_audit_email(self):
        run_scheduled_notifications()
        self.assertEqual(self.digests(), [])
