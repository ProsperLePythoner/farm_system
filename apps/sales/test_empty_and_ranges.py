"""Tests for finding 16 (empty states) and finding 18 (custom date range cap)."""

from datetime import date

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.customers.models import Customer

from .forms import (
    FinancialAuditFilterForm,
    OrderFilterForm,
    PaymentRegisterFilterForm,
    SalesReportPeriodForm,
)
from .models import Order


class EmptyStateTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        admin = get_user_model().objects.create_superuser("empty-admin", "e@example.test", "pw-12345-pw")
        self.client.force_login(admin)

    def test_brand_new_system_says_nothing_is_recorded_yet(self):
        orders = self.client.get(reverse("sales:order-list"))
        payments = self.client.get(reverse("sales:payment-register"))

        self.assertContains(orders, "No orders have been recorded yet.")
        self.assertNotContains(orders, "No orders match")
        self.assertContains(payments, "No payment records have been recorded yet.")

    def test_filters_that_hide_everything_say_so_once_records_exist(self):
        customer = Customer.objects.create(customer_name="Old Buyer", customer_phone="0712 345 678")
        Order.objects.create(customer=customer, order_date=date(2020, 1, 1))

        response = self.client.get(reverse("sales:order-list"))  # defaults to "this month"

        self.assertContains(response, "No orders match the selected filters.")
        self.assertNotContains(response, "recorded yet")


class CustomPeriodCapTests(TestCase):
    def data(self, start, end):
        return {"period": "custom", "start_date": start, "end_date": end}

    def test_absurdly_long_ranges_are_rejected_by_period_limited_forms(self):
        for form_class in (
            SalesReportPeriodForm,
            FinancialAuditFilterForm,
            OrderFilterForm,
        ):
            with self.subTest(form=form_class.__name__):
                form = form_class(self.data("0001-01-01", "2026-01-01"))
                self.assertFalse(form.is_valid())
                self.assertIn("end_date", form.errors)

    def test_a_range_of_up_to_five_years_is_fine(self):
        for form_class in (SalesReportPeriodForm, PaymentRegisterFilterForm):
            with self.subTest(form=form_class.__name__):
                self.assertTrue(form_class(self.data("2022-01-01", "2026-01-01")).is_valid())

    def test_start_after_end_still_reports_its_own_error(self):
        form = SalesReportPeriodForm(self.data("2026-02-01", "2026-01-01"))
        self.assertFalse(form.is_valid())

    def test_payment_register_accepts_historical_periods_longer_than_five_years(self):
        form = PaymentRegisterFilterForm(
            self.data("1900-01-01", "9999-12-31")
        )
        self.assertTrue(form.is_valid())
