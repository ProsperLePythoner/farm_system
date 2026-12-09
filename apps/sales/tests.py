"""Regression tests for order totals, harvest-linked items, and protection rules."""

import csv
from io import StringIO
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.core.management import call_command
from django.contrib.auth.models import Group
from django.utils import timezone

from apps.crops.models import Crop, Field, Planting
from apps.customers.models import Customer
from apps.harvests.models import Harvest

from .models import FinancialAuditLog, Order, OrderItem, Payment
from .reports import build_sales_report, reporting_period


class SalesOrderWorkflowTests(TestCase):
    """Exercise the currently implemented order lifecycle and legacy item path."""

    def setUp(self):
        admin = get_user_model().objects.create_superuser(
            username="workflow-admin",
            email="admin@example.test",
            password="test-password",
        )
        self.client.force_login(admin)
        self.customer = Customer.objects.create(
            customer_name="Mlimani Market",
            customer_phone="+255 700 123456",
        )
        self.field = Field.objects.create(
            field_name="North plot",
            field_size=Decimal("1.00"),
        )
        self.tomatoes = Crop.objects.create(
            crop_name="Tomatoes",
            maturity_days=60,
            unit="kg",
        )
        self.onions = Crop.objects.create(
            crop_name="Onions",
            maturity_days=90,
            unit="kg",
        )
        self.tomato_harvest = self.make_harvest(
            self.tomatoes, Decimal("200.00"), date(2026, 10, 1)
        )
        self.onion_harvest = self.make_harvest(
            self.onions, Decimal("100.00"), date(2026, 10, 2)
        )

    def make_harvest(self, crop, quantity, harvested_on):
        planting = Planting.objects.create(
            crop=crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("20.00"),
            planting_date=date(2026, 1, 1),
        )
        return Harvest.objects.create(
            planting=planting,
            harvesting_date=harvested_on,
            quantity_harvested=quantity,
            unit=crop.unit,
        )

    def order_form_data(self):
        return {
            "customer": str(self.customer.pk),
            "order_date": "2026-10-05",
            "notes": "",
            "items-TOTAL_FORMS": "2",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-harvest": str(self.tomato_harvest.pk),
            "items-0-quantity": "50.00",
            "items-0-unit_price": "2000.00",
            "items-1-harvest": str(self.onion_harvest.pk),
            "items-1-quantity": "20.00",
            "items-1-unit_price": "1500.00",
        }

    def test_order_list_displays_orders_and_create_action(self):
        order = self.make_order_with_item()

        response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2026-10-01",
                "end_date": "2026-10-31",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mlimani Market")
        self.assertContains(response, "TSh 100,000.00")
        self.assertContains(
            response,
            reverse("sales:order-detail", args=[order.pk]),
        )
        self.assertContains(response, reverse("sales:order-create"))

    def test_order_create_saves_order_and_harvest_linked_items(self):
        response = self.client.post(
            reverse("sales:order-create"),
            self.order_form_data(),
        )

        order = Order.objects.get()
        self.assertRedirects(
            response,
            reverse("sales:order-detail", args=[order.pk]),
        )
        items = list(order.items.select_related("crop", "harvest").order_by("pk"))
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].crop, self.tomatoes)
        self.assertEqual(items[0].harvest, self.tomato_harvest)
        self.assertEqual(items[0].unit, "kg")
        self.assertEqual(items[0].line_total, Decimal("100000.00"))
        self.assertEqual(items[1].line_total, Decimal("30000.00"))
        self.assertEqual(order.total_amount, Decimal("130000.00"))

    def test_order_creation_shows_one_success_message(self):
        response = self.client.post(
            reverse("sales:order-create"),
            self.order_form_data(),
            follow=True,
        )

        self.assertContains(response, "Order created.")
        self.assertEqual(response.content.count(b"Order created."), 1)

    def test_order_create_requires_harvest_for_new_line_items(self):
        data = self.order_form_data()
        data.update({
            "items-TOTAL_FORMS": "1",
            "items-1-harvest": "",
            "items-1-quantity": "",
            "items-1-unit_price": "",
            "items-0-harvest": "",
        })

        response = self.client.post(reverse("sales:order-create"), data)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Order.objects.exists())
        self.assertContains(response, "Select a harvest for this sale item.")

    def test_order_create_requires_at_least_one_item(self):
        data = self.order_form_data()
        data.update({
            "items-TOTAL_FORMS": "1",
            "items-0-harvest": "",
            "items-0-quantity": "",
            "items-0-unit_price": "",
        })

        response = self.client.post(reverse("sales:order-create"), data)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Order.objects.exists())
        self.assertContains(response, "An order must contain at least one item.")

    def test_order_detail_shows_totals_and_harvest_source(self):
        order = self.make_order_with_item()
        Payment.objects.create(
            order=order,
            amount_paid=Decimal("80000.00"),
            payment_date=date(2026, 10, 5),
        )

        response = self.client.get(reverse("sales:order-detail", args=[order.pk]))

        self.assertContains(response, "Tomatoes")
        self.assertContains(response, "North plot")
        self.assertContains(response, "TSh 2,000.00 / kg")
        self.assertContains(response, "TSh 100,000.00")
        self.assertContains(response, "TSh 80,000.00")
        self.assertContains(response, "TSh 20,000.00")

    def test_order_form_explains_unit_price_and_remove_item_behavior(self):
        order = self.make_order_with_item()

        response = self.client.get(reverse("sales:order-update", args=[order.pk]))

        self.assertContains(response, "Unit price")
        self.assertContains(response, "Price for one unit of the selected harvest produce.")
        self.assertContains(response, "Quantity multiplied by unit price gives the line total.")
        self.assertContains(response, "Remove this item")
        self.assertContains(response, "Removed when you save the order.")

    def test_removing_first_middle_or_last_order_item_keeps_other_rows(self):
        for removed_index in range(3):
            with self.subTest(removed_index=removed_index):
                order = self.make_order_with_item()
                items = [
                    order.items.get(),
                    OrderItem.objects.create(
                        order=order,
                        crop=self.tomatoes,
                        harvest=self.tomato_harvest,
                        quantity=Decimal("10.00"),
                        unit_price=Decimal("2000.00"),
                        unit="kg",
                    ),
                    OrderItem.objects.create(
                        order=order,
                        crop=self.tomatoes,
                        harvest=self.tomato_harvest,
                        quantity=Decimal("15.00"),
                        unit_price=Decimal("2000.00"),
                        unit="kg",
                    ),
                ]
                data = {
                    "customer": str(self.customer.pk),
                    "order_date": "2026-10-05",
                    "notes": "",
                    "items-TOTAL_FORMS": "3",
                    "items-INITIAL_FORMS": "3",
                    "items-MIN_NUM_FORMS": "0",
                    "items-MAX_NUM_FORMS": "1000",
                }
                for index, item in enumerate(items):
                    data.update({
                        f"items-{index}-id": str(item.pk),
                        f"items-{index}-harvest": str(self.tomato_harvest.pk),
                        f"items-{index}-quantity": str(item.quantity),
                        f"items-{index}-unit_price": str(item.unit_price),
                    })
                data[f"items-{removed_index}-DELETE"] = "on"

                response = self.client.post(
                    reverse("sales:order-update", args=[order.pk]),
                    data,
                )

                self.assertRedirects(
                    response,
                    reverse("sales:order-detail", args=[order.pk]),
                )
                remaining_ids = set(
                    order.items.values_list("pk", flat=True)
                )
                expected_ids = {
                    item.pk for index, item in enumerate(items)
                    if index != removed_index
                }
                self.assertEqual(remaining_ids, expected_ids)

    def test_order_can_be_updated_without_losing_existing_line(self):
        order = self.make_order_with_item()
        response = self.client.post(
            reverse("sales:order-update", args=[order.pk]),
            {
                "customer": str(self.customer.pk),
                "order_date": "2026-10-06",
                "notes": "Updated",
                "items-TOTAL_FORMS": "2",
                "items-INITIAL_FORMS": "1",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                f"items-0-id": str(order.items.get().pk),
                "items-0-harvest": str(self.tomato_harvest.pk),
                "items-0-quantity": "45.00",
                "items-0-unit_price": "2000.00",
                "items-1-harvest": "",
                "items-1-quantity": "",
                "items-1-unit_price": "",
            },
        )

        self.assertRedirects(response, reverse("sales:order-detail", args=[order.pk]))
        order.refresh_from_db()
        item = order.items.get()
        self.assertEqual(order.order_date, date(2026, 10, 6))
        self.assertEqual(item.quantity, Decimal("45.00"))
        self.assertEqual(item.harvest, self.tomato_harvest)

    def test_legacy_crop_only_items_remain_readable(self):
        order = Order.objects.create(
            customer=self.customer,
            order_date=date(2026, 10, 5),
        )
        OrderItem.objects.create(
            order=order,
            crop=self.tomatoes,
            quantity=Decimal("3.00"),
            unit_price=Decimal("2000.00"),
            unit="kg",
        )

        response = self.client.get(reverse("sales:order-detail", args=[order.pk]))

        self.assertContains(response, "Legacy crop-only item")
        self.assertContains(response, "3.00 kg")

    def test_harvest_cannot_be_deleted_once_referenced_by_sale(self):
        self.make_order_with_item()

        with self.assertRaises(ProtectedError):
            self.tomato_harvest.delete()

    def test_order_cannot_be_deleted_when_it_has_payment_history(self):
        order = self.make_order_with_item()
        Payment.objects.create(
            order=order,
            amount_paid=Decimal("10.00"),
            payment_date=date(2026, 10, 5),
        )

        response = self.client.post(
            reverse("sales:order-delete", args=[order.pk])
        )

        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "payment history", status_code=409)
        self.assertTrue(Order.objects.filter(pk=order.pk).exists())

    def test_order_without_payment_history_can_be_deleted(self):
        order = self.make_order_with_item()

        response = self.client.post(
            reverse("sales:order-delete", args=[order.pk])
        )

        self.assertRedirects(response, reverse("sales:order-list"))
        self.assertFalse(Order.objects.filter(pk=order.pk).exists())

    def test_order_item_rejects_harvest_for_another_crop(self):
        item = OrderItem(
            order=Order(customer=self.customer, order_date=date(2026, 10, 5)),
            crop=self.onions,
            harvest=self.tomato_harvest,
            quantity=Decimal("1.00"),
            unit_price=Decimal("1.00"),
            unit="kg",
        )

        with self.assertRaises(ValidationError):
            item.full_clean()

    def make_order_with_item(self):
        order = Order.objects.create(
            customer=self.customer,
            order_date=date(2026, 10, 5),
        )
        OrderItem.objects.create(
            order=order,
            crop=self.tomatoes,
            harvest=self.tomato_harvest,
            quantity=Decimal("50.00"),
            unit_price=Decimal("2000.00"),
            unit="kg",
        )
        return order


class PaymentEditingAndDeletionTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.customer = Customer.objects.create(
            customer_name="Payment Customer",
            customer_phone="+255 700 000001",
        )
        self.field = Field.objects.create(field_name="Payment field", field_size=Decimal("1.00"))
        self.crop = Crop.objects.create(crop_name="Maize", maturity_days=90, unit="kg")
        planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("10.00"),
            planting_date=date(2026, 9, 1),
        )
        harvest = Harvest.objects.create(
            planting=planting,
            harvesting_date=date(2026, 10, 1),
            quantity_harvested=Decimal("100.00"),
            unit="kg",
        )
        self.order = Order.objects.create(customer=self.customer, order_date=date(2026, 10, 5))
        OrderItem.objects.create(
            order=self.order,
            crop=self.crop,
            harvest=harvest,
            quantity=Decimal("100.00"),
            unit_price=Decimal("1000.00"),
            unit="kg",
        )
        self.payment = Payment.objects.create(
            order=self.order,
            amount_paid=Decimal("40000.00"),
            payment_date=date(2026, 10, 5),
        )

    def make_user(self, username, role):
        user = get_user_model().objects.create_user(
            username=username,
            password="test-password",
        )
        user.groups.add(Group.objects.get(name=role))
        return user

    def test_administrator_can_edit_and_delete_payment(self):
        user = self.make_user("payment-administrator", "Administrator")
        self.client.force_login(user)

        edit_url = reverse("sales:payment-update", args=[self.order.pk, self.payment.pk])
        response = self.client.post(edit_url, {
            "amount_paid": "50000.00",
            "payment_date": "2026-10-06",
        })
        self.assertRedirects(response, reverse("sales:order-detail", args=[self.order.pk]))

        delete_url = reverse("sales:payment-delete", args=[self.order.pk, self.payment.pk])
        response = self.client.post(delete_url)
        self.assertRedirects(response, reverse("sales:order-detail", args=[self.order.pk]))
        self.assertFalse(Payment.objects.filter(pk=self.payment.pk).exists())

    def test_sales_manager_can_edit_and_delete_payment(self):
        user = self.make_user("payment-sales-manager", "Sales Manager")
        self.client.force_login(user)

        edit_url = reverse("sales:payment-update", args=[self.order.pk, self.payment.pk])
        response = self.client.post(edit_url, {
            "amount_paid": "60000.00",
            "payment_date": "2026-10-06",
        })
        self.assertRedirects(response, reverse("sales:order-detail", args=[self.order.pk]))

        delete_url = reverse("sales:payment-delete", args=[self.order.pk, self.payment.pk])
        response = self.client.post(delete_url)
        self.assertRedirects(response, reverse("sales:order-detail", args=[self.order.pk]))

    def test_unauthorized_roles_cannot_edit_or_delete_payments(self):
        for role in ("Farm Manager", "Harvest Manager", "Staff"):
            with self.subTest(role=role):
                user = self.make_user(f"payment-{role.lower().replace(' ', '-')}", role)
                self.client.force_login(user)
                edit_url = reverse("sales:payment-update", args=[self.order.pk, self.payment.pk])
                delete_url = reverse("sales:payment-delete", args=[self.order.pk, self.payment.pk])
                self.assertEqual(self.client.get(edit_url).status_code, 403)
                self.assertEqual(self.client.post(edit_url, {"amount_paid": "1.00", "payment_date": "2026-10-06"}).status_code, 403)
                self.assertEqual(self.client.get(delete_url).status_code, 403)
                self.assertEqual(self.client.post(delete_url).status_code, 403)

        self.payment.refresh_from_db()
        self.assertEqual(self.payment.amount_paid, Decimal("40000.00"))

    def test_edit_updates_payment_and_order_financials(self):
        user = self.make_user("edit-financials", "Administrator")
        self.client.force_login(user)
        response = self.client.post(
            reverse("sales:payment-update", args=[self.order.pk, self.payment.pk]),
            {"amount_paid": "70000.00", "payment_date": "2026-10-07"},
        )
        self.assertRedirects(response, reverse("sales:order-detail", args=[self.order.pk]))
        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.payment.amount_paid, Decimal("70000.00"))
        self.assertEqual(self.payment.payment_date, date(2026, 10, 7))
        self.assertEqual(self.order.total_paid, Decimal("70000.00"))
        self.assertEqual(self.order.outstanding_balance, Decimal("30000.00"))
        self.assertEqual(self.order.status, "partial")

    def test_delete_get_is_confirm_only_and_post_updates_financials(self):
        user = self.make_user("delete-financials", "Sales Manager")
        self.client.force_login(user)
        url = reverse("sales:payment-delete", args=[self.order.pk, self.payment.pk])

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Deleting this payment")
        self.assertTrue(Payment.objects.filter(pk=self.payment.pk).exists())

        response = self.client.post(url)
        self.assertRedirects(response, reverse("sales:order-detail", args=[self.order.pk]))
        self.order.refresh_from_db()
        self.assertFalse(Payment.objects.filter(pk=self.payment.pk).exists())
        self.assertEqual(self.order.total_paid, Decimal("0"))
        self.assertEqual(self.order.outstanding_balance, Decimal("100000.00"))
        self.assertEqual(self.order.status, "pending")

    def test_manipulated_order_urls_do_not_reach_another_orders_payment(self):
        other_order = Order.objects.create(customer=self.customer, order_date=date(2026, 10, 6))
        OrderItem.objects.create(
            order=other_order,
            crop=self.crop,
            quantity=Decimal("10.00"),
            unit_price=Decimal("1000.00"),
            unit="kg",
        )
        user = self.make_user("payment-manipulation", "Administrator")
        self.client.force_login(user)

        edit_url = reverse("sales:payment-update", args=[other_order.pk, self.payment.pk])
        delete_url = reverse("sales:payment-delete", args=[other_order.pk, self.payment.pk])
        self.assertEqual(self.client.get(edit_url).status_code, 404)
        self.assertEqual(self.client.post(delete_url).status_code, 404)
        self.payment.refresh_from_db()
        self.assertTrue(Payment.objects.filter(pk=self.payment.pk, order=self.order).exists())

    def test_payment_creation_still_works(self):
        user = self.make_user("payment-create", "Sales Manager")
        self.client.force_login(user)
        response = self.client.post(
            reverse("sales:payment-create", args=[self.order.pk]),
            {"amount_paid": "20000.00", "payment_date": "2026-10-08"},
        )
        self.assertRedirects(response, reverse("sales:order-detail", args=[self.order.pk]))
        self.assertTrue(Payment.objects.filter(order=self.order, amount_paid=Decimal("20000.00")).exists())


class HistoricalSalesFilteringTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        admin = get_user_model().objects.create_superuser(
            username="history-admin",
            email="history@example.test",
            password="test-password",
        )
        self.client.force_login(admin)
        self.customer_a = Customer.objects.create(
            customer_name="A Customer",
            customer_phone="+255 700 100100",
        )
        self.customer_b = Customer.objects.create(
            customer_name="B Customer",
            customer_phone="+255 700 100200",
        )
        self.crop = Crop.objects.create(
            crop_name="Test Crop",
            maturity_days=60,
            unit="kg",
        )

    def make_order(self, customer, order_date, paid=None):
        order = Order.objects.create(customer=customer, order_date=order_date)
        OrderItem.objects.create(
            order=order,
            crop=self.crop,
            quantity=Decimal("1.00"),
            unit_price=Decimal("100.00"),
            unit="kg",
        )
        if paid is not None:
            Payment.objects.create(
                order=order,
                amount_paid=paid,
                payment_date=order_date,
            )
        return order

    def order_ids(self, response):
        return {order.pk for order in response.context["orders"]}

    def test_default_and_predefined_periods_filter_order_dates(self):
        order_dates = (
            date(2025, 12, 31),
            date(2026, 1, 1),
            date(2026, 9, 30),
            date(2026, 10, 1),
            date(2026, 11, 30),
            date(2026, 12, 1),
            date(2026, 12, 4),
            date(2026, 12, 5),
        )
        orders = {
            order_date: self.make_order(self.customer_a, order_date)
            for order_date in order_dates
        }
        cases = {
            "this_month": {
                date(2026, 12, 1),
                date(2026, 12, 4),
            },
            "previous_month": {date(2026, 11, 30)},
            "this_quarter": {
                date(2026, 10, 1),
                date(2026, 11, 30),
                date(2026, 12, 1),
                date(2026, 12, 4),
            },
            "this_year": {
                date(2026, 1, 1),
                date(2026, 9, 30),
                date(2026, 10, 1),
                date(2026, 11, 30),
                date(2026, 12, 1),
                date(2026, 12, 4),
            },
            "previous_year": {date(2025, 12, 31)},
        }

        with patch("apps.sales.views.timezone.localdate", return_value=date(2026, 12, 4)):
            default_response = self.client.get(reverse("sales:order-list"))
            self.assertEqual(default_response.context["selected_period"], "this_month")
            self.assertEqual(
                self.order_ids(default_response),
                {orders[day].pk for day in cases["this_month"]},
            )
            self.assertContains(default_response, "Showing December 1, 2026 – December 4, 2026")
            self.assertContains(default_response, 'id="custom-period-fields" hidden')
            for period, expected_dates in cases.items():
                with self.subTest(period=period):
                    response = self.client.get(
                        reverse("sales:order-list"),
                        {"period": period},
                    )
                    self.assertEqual(
                        self.order_ids(response),
                        {orders[day].pk for day in expected_dates},
                    )
                    self.assertEqual(response.context["selected_period"], period)

    def test_custom_period_shows_date_inputs_and_explains_selected_bounds(self):
        response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2024-02-01",
                "end_date": "2024-02-29",
            },
        )

        self.assertNotContains(response, 'id="custom-period-fields" hidden')
        self.assertContains(response, 'value="2024-02-01"')
        self.assertContains(response, 'value="2024-02-29"')
        self.assertContains(response, "Showing February 1, 2024 – February 29, 2024")

    def test_custom_period_requires_both_valid_ordered_dates(self):
        missing_end = self.client.get(
            reverse("sales:order-list"),
            {"period": "custom", "start_date": "2024-01-01"},
        )
        missing_start = self.client.get(
            reverse("sales:order-list"),
            {"period": "custom", "end_date": "2024-01-31"},
        )
        reversed_dates = self.client.get(
            reverse("sales:order-list"),
            {"period": "custom", "start_date": "2024-02-01", "end_date": "2024-01-31"},
        )

        self.assertEqual(self.order_ids(missing_end), set())
        self.assertContains(missing_end, "Enter an end date for the custom period.")
        self.assertEqual(self.order_ids(missing_start), set())
        self.assertContains(missing_start, "Enter a start date for the custom period.")
        self.assertEqual(self.order_ids(reversed_dates), set())
        self.assertContains(reversed_dates, "Start date cannot be later than end date.")

    def test_orders_within_selected_date_range(self):
        first = self.make_order(self.customer_a, date(2024, 5, 10))
        middle = self.make_order(self.customer_a, date(2024, 5, 15))
        outside = self.make_order(self.customer_a, date(2024, 5, 20))

        response = self.client.get(
            reverse("sales:order-list"),
            {"start_date": "2024-05-10", "end_date": "2024-05-15"},
        )

        self.assertEqual(self.order_ids(response), {first.pk, middle.pk})
        self.assertNotIn(outside.pk, self.order_ids(response))

    def test_start_and_end_dates_are_inclusive(self):
        start = self.make_order(self.customer_a, date(2023, 1, 1))
        end = self.make_order(self.customer_a, date(2023, 1, 31))
        self.make_order(self.customer_a, date(2023, 2, 1))

        response = self.client.get(
            reverse("sales:order-list"),
            {"start_date": "2023-01-01", "end_date": "2023-01-31"},
        )

        self.assertEqual(self.order_ids(response), {start.pk, end.pk})

    def test_start_date_only_filtering(self):
        response = self.client.get(
            reverse("sales:order-list"),
            {"period": "custom", "start_date": "2025-01-01"},
        )

        self.assertEqual(self.order_ids(response), set())
        self.assertContains(response, "Enter an end date for the custom period.")

    def test_end_date_only_filtering(self):
        response = self.client.get(
            reverse("sales:order-list"),
            {"period": "custom", "end_date": "2021-06-01"},
        )

        self.assertEqual(self.order_ids(response), set())
        self.assertContains(response, "Enter a start date for the custom period.")

    def test_invalid_date_input_is_reported(self):
        response = self.client.get(
            reverse("sales:order-list"),
            {"start_date": "not-a-date"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["filter_form"].errors)
        self.assertContains(response, "Enter a valid date.")

    def test_start_date_later_than_end_date_is_reported(self):
        response = self.client.get(
            reverse("sales:order-list"),
            {"start_date": "2025-12-01", "end_date": "2025-01-01"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Start date cannot be later than end date.")

    def test_customer_filtering(self):
        a_order = self.make_order(self.customer_a, date(2024, 1, 1))
        b_order = self.make_order(self.customer_b, date(2024, 1, 1))

        response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2024-01-01",
                "end_date": "2024-12-31",
                "customer": str(self.customer_a.pk),
            },
        )

        self.assertEqual(self.order_ids(response), {a_order.pk})
        self.assertNotIn(b_order.pk, self.order_ids(response))

    def test_payment_status_filters(self):
        unpaid = self.make_order(self.customer_a, date(2024, 1, 1))
        partial = self.make_order(self.customer_a, date(2024, 1, 2), paid=Decimal("40.00"))
        paid = self.make_order(self.customer_a, date(2024, 1, 3), paid=Decimal("100.00"))

        filters = {
            "period": "custom",
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
        }
        unpaid_response = self.client.get(reverse("sales:order-list"), {**filters, "payment": "unpaid"})
        partial_response = self.client.get(reverse("sales:order-list"), {**filters, "payment": "partial"})
        paid_response = self.client.get(reverse("sales:order-list"), {**filters, "payment": "paid"})

        self.assertEqual(self.order_ids(unpaid_response), {unpaid.pk, partial.pk})
        self.assertEqual(self.order_ids(partial_response), {partial.pk})
        self.assertEqual(self.order_ids(paid_response), {paid.pk})

    def test_combined_filters(self):
        expected = self.make_order(self.customer_a, date(2022, 7, 15), paid=Decimal("40.00"))
        self.make_order(self.customer_b, date(2022, 7, 15), paid=Decimal("40.00"))
        self.make_order(self.customer_a, date(2022, 7, 16), paid=Decimal("40.00"))
        self.make_order(self.customer_a, date(2022, 7, 15), paid=Decimal("100.00"))

        response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2022-07-15",
                "end_date": "2022-07-15",
                "customer": str(self.customer_a.pk),
                "payment": "partial",
            },
        )

        self.assertEqual(self.order_ids(response), {expected.pk})

    def test_pagination_preserves_filters(self):
        for index in range(27):
            self.make_order(
                self.customer_a,
                date(2020, 1, 1) if index == 0 else date(2021, 1, 1),
            )

        response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2021-01-01",
                "end_date": "2021-12-31",
                "customer": str(self.customer_a.pk),
                "payment": "unpaid",
            },
        )

        self.assertContains(response, "start_date=2021-01-01")
        self.assertContains(response, "customer=")
        self.assertContains(response, "payment=unpaid")
        self.assertContains(response, "Next")
        next_response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2021-01-01",
                "end_date": "2021-12-31",
                "customer": str(self.customer_a.pk),
                "payment": "unpaid",
                "page": "2",
            },
        )
        self.assertEqual(next_response.status_code, 200)
        self.assertEqual(len(next_response.context["orders"]), 1)

    def test_permission_restrictions_hide_and_ignore_payment_filter(self):
        staff = get_user_model().objects.create_user(
            username="history-staff",
            password="test-password",
        )
        staff.groups.add(Group.objects.get(name="Staff"))
        self.client.force_login(staff)
        unpaid = self.make_order(self.customer_a, date(2024, 1, 1))

        response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2024-01-01",
                "end_date": "2024-12-31",
                "payment": "paid",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.order_ids(response), {unpaid.pk})
        self.assertNotContains(response, 'name="payment"')
        self.assertNotContains(response, "Paid")

    def test_historical_orders_from_previous_years_are_retrievable(self):
        old = self.make_order(self.customer_a, date(2018, 3, 14))
        recent = self.make_order(self.customer_a, date(2026, 3, 14))

        response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2018-01-01",
                "end_date": "2018-12-31",
            },
        )

        self.assertEqual(self.order_ids(response), {old.pk})
        self.assertNotIn(recent.pk, self.order_ids(response))


class PaymentDueDateTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.admin = get_user_model().objects.create_superuser(
            username="due-date-admin",
            email="due-date@example.test",
            password="test-password",
        )
        self.client.force_login(self.admin)
        self.customer = Customer.objects.create(
            customer_name="Due Date Customer",
            customer_phone="+255 700 222333",
        )
        self.field = Field.objects.create(
            field_name="Due date field",
            field_size=Decimal("1.00"),
        )
        self.crop = Crop.objects.create(
            crop_name="Beans",
            maturity_days=60,
            unit="kg",
        )
        planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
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

    def make_order(self, due_date=None):
        order = Order.objects.create(
            customer=self.customer,
            order_date=date(2026, 3, 1),
            payment_due_date=due_date,
        )
        OrderItem.objects.create(
            order=order,
            crop=self.crop,
            harvest=self.harvest,
            quantity=Decimal("10.00"),
            unit_price=Decimal("100.00"),
            unit="kg",
        )
        return order

    def order_form_data(self, due_date):
        return {
            "customer": str(self.customer.pk),
            "order_date": "2026-03-01",
            "payment_due_date": due_date,
            "notes": "",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-harvest": str(self.harvest.pk),
            "items-0-quantity": "10.00",
            "items-0-unit_price": "100.00",
        }

    def test_create_order_with_due_date(self):
        response = self.client.post(
            reverse("sales:order-create"),
            self.order_form_data("2026-03-31"),
        )

        order = Order.objects.get()
        self.assertRedirects(
            response,
            reverse("sales:order-detail", args=[order.pk]),
        )
        self.assertEqual(order.payment_due_date, date(2026, 3, 31))

    def test_create_order_without_due_date(self):
        response = self.client.post(
            reverse("sales:order-create"),
            self.order_form_data(""),
        )

        order = Order.objects.get()
        self.assertRedirects(
            response,
            reverse("sales:order-detail", args=[order.pk]),
        )
        self.assertIsNone(order.payment_due_date)

    def test_edit_and_clear_due_date(self):
        order = self.make_order(date(2026, 3, 31))

        response = self.client.post(
            reverse("sales:order-update", args=[order.pk]),
            {
                "customer": str(self.customer.pk),
                "order_date": "2026-03-01",
                "payment_due_date": "2026-04-15",
                "notes": "",
                "items-TOTAL_FORMS": "1",
                "items-INITIAL_FORMS": "1",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "items-0-id": str(order.items.get().pk),
                "items-0-harvest": str(self.harvest.pk),
                "items-0-quantity": "10.00",
                "items-0-unit_price": "100.00",
            },
        )
        self.assertRedirects(
            response,
            reverse("sales:order-detail", args=[order.pk]),
        )
        order.refresh_from_db()
        self.assertEqual(order.payment_due_date, date(2026, 4, 15))

        data = {
            "customer": str(self.customer.pk),
            "order_date": "2026-03-01",
            "payment_due_date": "",
            "notes": "",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "1",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-id": str(order.items.get().pk),
            "items-0-harvest": str(self.harvest.pk),
            "items-0-quantity": "10.00",
            "items-0-unit_price": "100.00",
        }
        response = self.client.post(
            reverse("sales:order-update", args=[order.pk]),
            data,
        )
        self.assertRedirects(
            response,
            reverse("sales:order-detail", args=[order.pk]),
        )
        order.refresh_from_db()
        self.assertIsNone(order.payment_due_date)

    def test_future_due_date_is_not_due(self):
        order = self.make_order(date(2026, 4, 1))
        with patch("apps.sales.models.timezone.localdate", return_value=date(2026, 3, 20)):
            self.assertEqual(order.payment_due_status, "not_yet_due")

    def test_due_today(self):
        order = self.make_order(date(2026, 3, 20))
        with patch("apps.sales.models.timezone.localdate", return_value=date(2026, 3, 20)):
            self.assertEqual(order.payment_due_status, "due_today")

    def test_overdue_order_with_outstanding_balance(self):
        order = self.make_order(date(2026, 3, 1))
        with patch("apps.sales.models.timezone.localdate", return_value=date(2026, 3, 20)):
            self.assertEqual(order.payment_due_status, "overdue")

    def test_fully_paid_order_is_never_overdue(self):
        order = self.make_order(date(2026, 3, 1))
        Payment.objects.create(
            order=order,
            amount_paid=Decimal("1000.00"),
            payment_date=date(2026, 3, 20),
        )
        with patch("apps.sales.models.timezone.localdate", return_value=date(2026, 3, 20)):
            self.assertEqual(order.payment_due_status, "paid")

    def test_partially_paid_overdue_order_remains_overdue(self):
        order = self.make_order(date(2026, 3, 1))
        Payment.objects.create(
            order=order,
            amount_paid=Decimal("400.00"),
            payment_date=date(2026, 3, 20),
        )
        with patch("apps.sales.models.timezone.localdate", return_value=date(2026, 3, 20)):
            self.assertEqual(order.payment_due_status, "overdue")

    def test_order_without_due_date_has_no_due_status(self):
        order = self.make_order(None)
        with patch("apps.sales.models.timezone.localdate", return_value=date(2026, 3, 20)):
            self.assertEqual(order.payment_due_status, "no_due_date")

    def test_due_date_is_visible_in_detail_and_list(self):
        order = self.make_order(date(2026, 4, 1))

        detail_response = self.client.get(
            reverse("sales:order-detail", args=[order.pk])
        )
        list_response = self.client.get(
            reverse("sales:order-list"),
            {
                "period": "custom",
                "start_date": "2026-04-01",
                "end_date": "2026-04-01",
            },
        )

        self.assertContains(detail_response, "Payment due date")
        self.assertContains(detail_response, "April 1, 2026")
        self.assertContains(list_response, "April 1, 2026")

    def test_read_only_user_cannot_edit_due_date(self):
        order = self.make_order(date(2026, 3, 31))
        staff = get_user_model().objects.create_user(
            username="due-date-staff",
            password="test-password",
        )
        staff.groups.add(Group.objects.get(name="Staff"))
        self.client.force_login(staff)

        response = self.client.post(
            reverse("sales:order-update", args=[order.pk]),
            self.order_form_data("2026-04-30"),
        )

        self.assertEqual(response.status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.payment_due_date, date(2026, 3, 31))


class SalesReportTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        admin = get_user_model().objects.create_superuser(
            username="sales-report-admin",
            email="sales-report@example.test",
            password="test-password",
        )
        self.admin = admin
        self.client.force_login(admin)
        self.customer = Customer.objects.create(
            customer_name="Report Customer",
            customer_phone="+255 700 222444",
        )
        self.crop = Crop.objects.create(
            crop_name="Report Maize",
            maturity_days=90,
            unit="kg",
        )

    def make_order(
        self,
        order_date,
        quantity="1.00",
        unit_price="100.00",
        due_date=None,
        unit="kg",
    ):
        order = Order.objects.create(
            customer=self.customer,
            order_date=order_date,
            payment_due_date=due_date,
        )
        OrderItem.objects.create(
            order=order,
            crop=self.crop,
            quantity=Decimal(quantity),
            unit_price=Decimal(unit_price),
            unit=unit,
        )
        return order

    def make_payment(self, order, amount, payment_date):
        return Payment.objects.create(
            order=order,
            amount_paid=Decimal(amount),
            payment_date=payment_date,
        )

    def report_for(self, start, end):
        period = reporting_period("custom", start, end)
        return build_sales_report(period, self.admin)

    def test_preset_reporting_periods_use_local_date(self):
        with patch("apps.sales.reports.timezone.localdate", return_value=date(2026, 12, 4)):
            this_month = reporting_period("this_month", None, None)
            previous_month = reporting_period("previous_month", None, None)
            previous_year = reporting_period("previous_year", None, None)
            this_quarter = reporting_period("this_quarter", None, None)
            this_year = reporting_period("this_year", None, None)

        self.assertEqual((this_month.start, this_month.end), (date(2026, 12, 1), date(2026, 12, 4)))
        self.assertEqual((previous_month.start, previous_month.end), (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual((previous_year.start, previous_year.end), (date(2025, 1, 1), date(2025, 12, 31)))
        self.assertEqual((this_quarter.start, this_quarter.end), (date(2026, 10, 1), date(2026, 12, 4)))
        self.assertEqual((this_year.start, this_year.end), (date(2026, 1, 1), date(2026, 12, 4)))

    def test_report_period_default_and_explanations_follow_selected_period(self):
        ranges = {
            "this_month": (date(2026, 12, 1), date(2026, 12, 4), "Showing December 1, 2026 – December 4, 2026"),
            "previous_month": (date(2026, 11, 1), date(2026, 11, 30), "Showing November 1, 2026 – November 30, 2026"),
            "this_quarter": (date(2026, 10, 1), date(2026, 12, 4), "Showing October 1, 2026 – December 4, 2026"),
            "this_year": (date(2026, 1, 1), date(2026, 12, 4), "Showing January 1, 2026 – December 4, 2026"),
            "previous_year": (date(2025, 1, 1), date(2025, 12, 31), "Showing January 1, 2025 – December 31, 2025"),
        }

        with patch("apps.sales.reports.timezone.localdate", return_value=date(2026, 12, 4)):
            default_response = self.client.get(reverse("sales:reports"))
            self.assertEqual(default_response.context["selected_period"], "this_month")
            self.assertEqual(
                (
                    default_response.context["report"].period.start,
                    default_response.context["report"].period.end,
                ),
                ranges["this_month"][:2],
            )
            self.assertContains(default_response, ranges["this_month"][2])
            self.assertContains(default_response, 'id="custom-period-fields" hidden')

            for key, (start, end, explanation) in ranges.items():
                with self.subTest(period=key):
                    response = self.client.get(
                        reverse("sales:reports"),
                        {"period": key},
                    )
                    self.assertEqual(response.context["selected_period"], key)
                    self.assertContains(response, f'value="{key}" selected')
                    self.assertEqual(
                        (
                            response.context["report"].period.start,
                            response.context["report"].period.end,
                        ),
                        (start, end),
                    )
                    self.assertContains(response, explanation)
                    self.assertContains(response, 'id="custom-period-fields" hidden')

    def test_custom_dates_are_visible_and_explained(self):
        response = self.client.get(
            reverse("sales:reports"),
            {
                "period": "custom",
                "start_date": "2024-02-01",
                "end_date": "2024-02-29",
            },
        )

        self.assertEqual(response.context["selected_period"], "custom")
        self.assertContains(response, 'id="custom-period-fields"')
        self.assertNotContains(response, 'id="custom-period-fields" hidden')
        self.assertContains(response, 'value="2024-02-01"')
        self.assertContains(response, 'value="2024-02-29"')
        self.assertContains(response, "Showing February 1, 2024 – February 29, 2024")
        self.assertEqual(
            (
                response.context["report"].period.start,
                response.context["report"].period.end,
            ),
            (date(2024, 2, 1), date(2024, 2, 29)),
        )

    def test_custom_range_is_inclusive_and_supports_historical_years(self):
        self.make_order(date(2018, 2, 1))
        self.make_order(date(2018, 2, 28))
        self.make_order(date(2018, 3, 1))

        response = self.client.get(
            reverse("sales:reports"),
            {
                "period": "custom",
                "start_date": "2018-02-01",
                "end_date": "2018-02-28",
            },
        )

        self.assertEqual(response.status_code, 200)
        report = response.context["report"]
        self.assertEqual(report.total_sales, Decimal("200.00"))
        self.assertEqual(report.order_count, 2)
        self.assertEqual({row["month"] for row in report.monthly_trend}, {date(2018, 2, 1)})

    def test_custom_period_requires_both_valid_ordered_dates(self):
        missing = self.client.get(
            reverse("sales:reports"),
            {"period": "custom", "start_date": "2026-01-01"},
        )
        reversed_dates = self.client.get(
            reverse("sales:reports"),
            {"period": "custom", "start_date": "2026-02-01", "end_date": "2026-01-01"},
        )
        invalid_date = self.client.get(
            reverse("sales:reports"),
            {"period": "custom", "start_date": "bad", "end_date": "2026-01-01"},
        )

        self.assertIsNone(missing.context["report"])
        self.assertContains(missing, "Enter an end date")
        self.assertIsNone(reversed_dates.context["report"])
        self.assertContains(reversed_dates, "Start date cannot be later")
        self.assertIsNone(invalid_date.context["report"])
        self.assertContains(invalid_date, "Enter a valid date")

    def test_sales_orders_and_average_use_order_dates(self):
        self.make_order(date(2026, 6, 1), quantity="2.00", unit_price="100.00")
        self.make_order(date(2026, 6, 30), quantity="1.00", unit_price="300.00")
        self.make_order(date(2026, 5, 31), quantity="1.00", unit_price="50.00")
        self.make_order(date(2026, 7, 1), quantity="1.00", unit_price="900.00")

        report = self.report_for(date(2026, 6, 1), date(2026, 6, 30))

        self.assertEqual(report.total_sales, Decimal("500.00"))
        self.assertEqual(report.order_count, 2)
        self.assertEqual(report.average_order_value, Decimal("250.00"))

    def test_collections_include_older_orders_and_filter_by_payment_date(self):
        older_order = self.make_order(date(2020, 1, 1))
        self.make_payment(older_order, "20.00", date(2026, 6, 1))
        self.make_payment(older_order, "30.00", date(2026, 6, 30))
        self.make_payment(older_order, "40.00", date(2026, 5, 31))
        self.make_payment(older_order, "50.00", date(2026, 7, 1))

        report = self.report_for(date(2026, 6, 1), date(2026, 6, 30))

        self.assertEqual(report.collections_total, Decimal("50.00"))
        self.assertEqual(report.payment_count, 2)

    def test_current_and_historical_outstanding_are_distinguished(self):
        period_order = self.make_order(date(2026, 6, 10), quantity="2.00", unit_price="100.00")
        older_order = self.make_order(date(2026, 5, 10), quantity="1.00", unit_price="50.00")
        self.make_payment(older_order, "20.00", date(2026, 5, 31))
        self.make_payment(older_order, "30.00", date(2026, 6, 15))
        self.make_payment(period_order, "50.00", date(2026, 7, 1))

        report = self.report_for(date(2026, 6, 1), date(2026, 6, 30))

        self.assertEqual(report.current_period_outstanding, Decimal("150.00"))
        self.assertEqual(report.outstanding_as_of_end, Decimal("200.00"))

    def test_historical_and_overdue_balances_respect_end_date_and_due_status(self):
        overdue_partial = self.make_order(date(2026, 4, 1), due_date=date(2026, 5, 1))
        self.make_payment(overdue_partial, "40.00", date(2026, 5, 30))

        self.make_order(date(2026, 4, 2), due_date=date(2026, 6, 30))
        self.make_order(date(2026, 4, 3), due_date=date(2026, 7, 1))
        paid_overdue = self.make_order(date(2026, 4, 4), due_date=date(2026, 5, 1))
        self.make_payment(paid_overdue, "100.00", date(2026, 6, 1))
        overdue_paid_later = self.make_order(date(2026, 4, 5), due_date=date(2026, 5, 1))
        self.make_payment(overdue_paid_later, "100.00", date(2026, 7, 1))
        self.make_order(date(2026, 4, 6))
        self.make_order(date(2026, 7, 1), due_date=date(2026, 5, 1))

        report = self.report_for(date(2026, 6, 1), date(2026, 6, 30))

        self.assertEqual(report.outstanding_as_of_end, Decimal("460.00"))
        self.assertEqual(report.overdue_as_of_end, Decimal("160.00"))

    def test_crop_breakdown_keeps_different_units_separate(self):
        self.make_order(date(2026, 3, 1), quantity="2.00", unit_price="25.00", unit="kg")
        self.make_order(date(2026, 3, 2), quantity="3.00", unit_price="40.00", unit="bag")

        report = self.report_for(date(2026, 3, 1), date(2026, 3, 31))

        self.assertEqual(len(report.crop_breakdown), 2)
        self.assertEqual(
            {(row["unit"], row["quantity_sold"], row["sales_value"]) for row in report.crop_breakdown},
            {
                ("kg", Decimal("2.00"), Decimal("50.00")),
                ("bag", Decimal("3.00"), Decimal("120.00")),
            },
        )
        self.assertEqual(sum(row["share_percent"] for row in report.crop_breakdown), Decimal("100"))

    def test_monthly_trend_includes_inactive_months_and_separate_collection_dates(self):
        self.make_order(date(2026, 1, 10), quantity="1.00", unit_price="100.00")
        old_order = self.make_order(date(2025, 12, 1))
        self.make_order(date(2026, 3, 10), quantity="2.00", unit_price="100.00")
        self.make_payment(old_order, "25.00", date(2026, 2, 10))

        report = self.report_for(date(2026, 1, 1), date(2026, 3, 31))

        self.assertEqual(len(report.monthly_trend), 3)
        self.assertEqual(
            [(row["sales"], row["collections"]) for row in report.monthly_trend],
            [
                (Decimal("100.00"), Decimal("0.00")),
                (Decimal("0.00"), Decimal("25.00")),
                (Decimal("200.00"), Decimal("0.00")),
            ],
        )

    def test_report_permission_and_payment_metrics_are_restricted(self):
        staff = get_user_model().objects.create_user(
            username="sales-report-staff",
            password="test-password",
        )
        staff.groups.add(Group.objects.get(name="Staff"))
        self.make_order(date(2026, 1, 10))
        self.client.force_login(staff)

        response = self.client.get(reverse("sales:reports"))

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["report"].collections_total)
        self.assertNotContains(response, "Collections")

        farm_manager = get_user_model().objects.create_user(
            username="sales-report-farm-manager",
            password="test-password",
        )
        farm_manager.groups.add(Group.objects.get(name="Farm Manager"))
        self.client.force_login(farm_manager)
        self.assertEqual(self.client.get(reverse("sales:reports")).status_code, 403)

    def test_empty_historical_period_renders_empty_state_and_zero_metrics(self):
        response = self.client.get(
            reverse("sales:reports"),
            {
                "period": "custom",
                "start_date": "2010-01-01",
                "end_date": "2010-01-31",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["report"].total_sales, Decimal("0.00"))
        self.assertEqual(response.context["report"].monthly_trend[0]["sales"], Decimal("0.00"))
        self.assertContains(response, "No sales or collections were recorded")


class PaymentRegisterTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        admin = get_user_model().objects.create_superuser(
            username="payment-register-admin",
            email="payment-register@example.test",
            password="test-password",
        )
        self.client.force_login(admin)
        self.customer_a = Customer.objects.create(
            customer_name="Amani Grocers",
            customer_phone="+255 700 555101",
        )
        self.customer_b = Customer.objects.create(
            customer_name="Bahari Foods",
            customer_phone="+255 700 555202",
        )
        self.crop = Crop.objects.create(
            crop_name="Register Maize",
            maturity_days=90,
            unit="kg",
        )

    def make_order(self, customer, order_date):
        order = Order.objects.create(customer=customer, order_date=order_date)
        OrderItem.objects.create(
            order=order,
            crop=self.crop,
            quantity=Decimal("10.00"),
            unit_price=Decimal("10.00"),
            unit="kg",
        )
        return order

    def make_payment(self, order, amount, payment_date):
        return Payment.objects.create(
            order=order,
            amount_paid=Decimal(amount),
            payment_date=payment_date,
        )

    def payment_ids(self, response):
        return [payment.pk for payment in response.context["payments"]]

    def get_register(self, params=None):
        params = dict(params or {})
        if "period" not in params:
            params.setdefault("period", "custom")
            params.setdefault("start_date", "1900-01-01")
            params.setdefault("end_date", "9999-12-31")
        return self.client.get(reverse("sales:payment-register"), params)

    def test_register_defaults_to_this_month_and_preset_periods_filter_payment_dates(self):
        order = self.make_order(self.customer_a, date(2018, 1, 1))
        month_start = self.make_payment(order, "10.00", date(2026, 12, 1))
        today_payment = self.make_payment(order, "20.00", date(2026, 12, 4))
        previous_month = self.make_payment(order, "30.00", date(2026, 11, 30))
        quarter_start = self.make_payment(order, "40.00", date(2026, 10, 1))
        year_start = self.make_payment(order, "50.00", date(2026, 1, 1))
        previous_year = self.make_payment(order, "60.00", date(2025, 12, 31))

        with patch("apps.sales.views.timezone.localdate", return_value=date(2026, 12, 4)):
            default_response = self.client.get(reverse("sales:payment-register"))
            previous_month_response = self.get_register({"period": "previous_month"})
            quarter_response = self.get_register({"period": "this_quarter"})
            year_response = self.get_register({"period": "this_year"})
            previous_year_response = self.get_register({"period": "previous_year"})

        self.assertEqual(default_response.context["selected_period"], "this_month")
        self.assertEqual(set(self.payment_ids(default_response)), {month_start.pk, today_payment.pk})
        self.assertContains(default_response, "Showing December 1, 2026 – December 4, 2026")
        self.assertEqual(self.payment_ids(previous_month_response), [previous_month.pk])
        self.assertContains(previous_month_response, "Showing November 1, 2026 – November 30, 2026")
        self.assertEqual(
            set(self.payment_ids(quarter_response)),
            {month_start.pk, today_payment.pk, previous_month.pk, quarter_start.pk},
        )
        self.assertContains(quarter_response, "Showing October 1, 2026 – December 4, 2026")
        self.assertEqual(
            set(self.payment_ids(year_response)),
            {month_start.pk, today_payment.pk, previous_month.pk, quarter_start.pk, year_start.pk},
        )
        self.assertContains(year_response, "Showing January 1, 2026 – December 4, 2026")
        self.assertEqual(self.payment_ids(previous_year_response), [previous_year.pk])
        self.assertContains(previous_year_response, "Showing January 1, 2025 – December 31, 2025")
        self.assertContains(default_response, 'id="custom-period-fields" hidden')

    def test_custom_period_shows_date_inputs_and_keeps_other_filters(self):
        order = self.make_order(self.customer_a, date(2018, 1, 1))
        expected = self.make_payment(order, "15.00", date(2024, 2, 1))
        self.make_payment(order, "25.00", date(2024, 2, 29))

        response = self.client.get(
            reverse("sales:payment-register"),
            {
                "period": "custom",
                "start_date": "2024-02-01",
                "end_date": "2024-02-01",
                "customer": str(self.customer_a.pk),
                "order": str(order.pk),
                "search": "Amani",
            },
        )

        self.assertEqual(self.payment_ids(response), [expected.pk])
        self.assertNotContains(response, 'id="custom-period-fields" hidden')
        self.assertContains(response, 'value="2024-02-01"')
        self.assertContains(response, 'value="custom" selected')
        self.assertContains(response, f'value="{self.customer_a.pk}" selected')
        self.assertContains(response, 'value="Amani"')
        self.assertContains(response, "Showing February 1, 2024 – February 1, 2024")

    def test_custom_period_requires_both_valid_dates(self):
        response = self.client.get(
            reverse("sales:payment-register"),
            {"period": "custom", "start_date": "2024-01-01"},
        )

        self.assertEqual(len(response.context["payments"]), 0)
        self.assertContains(response, "Enter an end date for the custom period.")

    def test_register_displays_multiple_customers_orders_and_newest_first(self):
        order_a = self.make_order(self.customer_a, date(2020, 1, 1))
        order_b = self.make_order(self.customer_b, date(2020, 1, 2))
        older = self.make_payment(order_a, "20.00", date(2024, 5, 1))
        newer = self.make_payment(order_b, "30.00", date(2024, 5, 10))
        same_day_later_pk = self.make_payment(order_a, "40.00", date(2024, 5, 10))

        response = self.get_register()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.payment_ids(response),
            [same_day_later_pk.pk, newer.pk, older.pk],
        )
        self.assertContains(response, self.customer_a.customer_name)
        self.assertContains(response, self.customer_b.customer_name)
        self.assertContains(response, reverse("sales:order-detail", args=[order_a.pk]))

    def test_payment_date_filters_are_inclusive_and_independent_of_order_dates(self):
        order = self.make_order(self.customer_a, date(2018, 1, 1))
        start = self.make_payment(order, "10.00", date(2024, 2, 1))
        end = self.make_payment(order, "20.00", date(2024, 2, 29))
        after = self.make_payment(order, "30.00", date(2024, 3, 1))

        response = self.get_register({
            "start_date": "2024-02-01",
            "end_date": "2024-02-29",
        })
        start_only = self.get_register({"start_date": "2024-02-29"})
        end_only = self.get_register({"end_date": "2024-02-01"})

        self.assertEqual(set(self.payment_ids(response)), {start.pk, end.pk})
        self.assertEqual(self.payment_ids(start_only), [after.pk, end.pk])
        self.assertEqual(self.payment_ids(end_only), [start.pk])

    def test_customer_and_order_filters_work_together(self):
        order_a = self.make_order(self.customer_a, date(2024, 1, 1))
        order_b = self.make_order(self.customer_a, date(2024, 1, 2))
        other_customer_order = self.make_order(self.customer_b, date(2024, 1, 3))
        expected = self.make_payment(order_a, "15.00", date(2024, 1, 10))
        self.make_payment(order_b, "25.00", date(2024, 1, 10))
        self.make_payment(other_customer_order, "35.00", date(2024, 1, 10))

        response = self.get_register({
            "customer": str(self.customer_a.pk),
            "order": str(order_a.pk),
        })

        self.assertEqual(self.payment_ids(response), [expected.pk])

    def test_search_matches_customer_name_or_order_reference(self):
        order_a = self.make_order(self.customer_a, date(2024, 1, 1))
        order_b = self.make_order(self.customer_b, date(2024, 1, 2))
        payment_a = self.make_payment(order_a, "10.00", date(2024, 1, 10))
        payment_b = self.make_payment(order_b, "20.00", date(2024, 1, 11))

        name_results = self.get_register({"search": "Amani"})
        order_results = self.get_register({"search": f"#{order_b.pk}"})

        self.assertEqual(self.payment_ids(name_results), [payment_a.pk])
        self.assertEqual(self.payment_ids(order_results), [payment_b.pk])

    def test_combined_date_customer_order_and_search_filters(self):
        order = self.make_order(self.customer_a, date(2019, 1, 1))
        expected = self.make_payment(order, "27.50", date(2025, 8, 20))
        self.make_payment(order, "12.00", date(2025, 8, 21))
        other_order = self.make_order(self.customer_b, date(2019, 1, 2))
        self.make_payment(other_order, "33.00", date(2025, 8, 20))

        response = self.get_register({
            "start_date": "2025-08-20",
            "end_date": "2025-08-20",
            "customer": str(self.customer_a.pk),
            "order": str(order.pk),
            "search": "Amani",
        })

        self.assertEqual(self.payment_ids(response), [expected.pk])

    def test_historical_payments_have_no_one_year_limit(self):
        old_order = self.make_order(self.customer_a, date(2010, 1, 1))
        old_payment = self.make_payment(old_order, "42.00", date(2012, 4, 5))

        response = self.get_register({
            "start_date": "2012-04-05",
            "end_date": "2012-04-05",
        })

        self.assertEqual(self.payment_ids(response), [old_payment.pk])

    def test_total_covers_all_filtered_pages_and_preserves_filters(self):
        order = self.make_order(self.customer_a, date(2020, 1, 1))
        for _ in range(26):
            self.make_payment(order, "5.25", date(2025, 6, 15))

        params = {
            "start_date": "2025-06-15",
            "customer": str(self.customer_a.pk),
            "order": str(order.pk),
        }
        response = self.get_register(params)

        self.assertEqual(len(response.context["payments"]), 25)
        self.assertEqual(response.context["payment_total"], Decimal("136.50"))
        self.assertContains(response, "Next")
        self.assertContains(response, "start_date=2025-06-15")
        self.assertContains(response, "customer=")
        self.assertContains(response, f"order={order.pk}")

        params["page"] = "2"
        second_page = self.get_register(params)
        self.assertEqual(len(second_page.context["payments"]), 1)
        self.assertEqual(second_page.context["payment_total"], Decimal("136.50"))

    def test_empty_and_invalid_filters_show_no_records_not_all_records(self):
        order = self.make_order(self.customer_a, date(2024, 1, 1))
        self.make_payment(order, "10.00", date(2024, 1, 10))

        with patch("apps.sales.views.timezone.localdate", return_value=date(2026, 12, 4)):
            default_empty = self.client.get(reverse("sales:payment-register"))
        empty = self.get_register({"customer": str(self.customer_b.pk)})
        invalid = self.get_register({"start_date": "invalid"})
        invalid_range = self.get_register({
            "start_date": "2024-01-20",
            "end_date": "2024-01-01",
        })

        self.assertEqual(empty.status_code, 200)
        self.assertEqual(len(empty.context["payments"]), 0)
        self.assertContains(empty, "No payments match")
        self.assertEqual(len(default_empty.context["payments"]), 0)
        self.assertContains(default_empty, "No payments match")
        self.assertNotContains(default_empty, "No payment records have been recorded yet.")
        self.assertEqual(len(invalid.context["payments"]), 0)
        self.assertContains(invalid, "Enter a valid date")
        self.assertEqual(len(invalid_range.context["payments"]), 0)
        self.assertContains(invalid_range, "Start date cannot be later")

    def test_register_actions_use_existing_payment_edit_and_delete_views(self):
        order = self.make_order(self.customer_a, date(2024, 1, 1))
        payment = self.make_payment(order, "40.00", date(2024, 1, 10))
        response = self.get_register()

        self.assertContains(
            response,
            reverse("sales:payment-update", args=[order.pk, payment.pk]),
        )
        self.assertContains(
            response,
            reverse("sales:payment-delete", args=[order.pk, payment.pk]),
        )

        overpayment_response = self.client.post(
            reverse("sales:payment-update", args=[order.pk, payment.pk]),
            {"amount_paid": "150.00", "payment_date": "2024-01-11"},
        )
        self.assertEqual(overpayment_response.status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.amount_paid, Decimal("40.00"))

        edit_response = self.client.post(
            reverse("sales:payment-update", args=[order.pk, payment.pk]),
            {"amount_paid": "50.00", "payment_date": "2024-01-11"},
        )
        self.assertRedirects(
            edit_response,
            reverse("sales:order-detail", args=[order.pk]),
        )
        order.refresh_from_db()
        self.assertEqual(order.total_paid, Decimal("50.00"))

        delete_url = reverse("sales:payment-delete", args=[order.pk, payment.pk])
        confirm_response = self.client.get(delete_url)
        self.assertEqual(confirm_response.status_code, 200)
        self.assertContains(confirm_response, "Delete this payment?")
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())
        delete_response = self.client.post(delete_url)
        self.assertRedirects(
            delete_response,
            reverse("sales:order-detail", args=[order.pk]),
        )
        order.refresh_from_db()
        self.assertEqual(order.total_paid, Decimal("0.00"))
        self.assertEqual(order.outstanding_balance, Decimal("100.00"))

    def test_register_and_management_links_respect_payment_permissions(self):
        order = self.make_order(self.customer_a, date(2024, 1, 1))
        payment = self.make_payment(order, "40.00", date(2024, 1, 10))
        staff = get_user_model().objects.create_user(
            username="payment-register-staff",
            password="test-password",
        )
        staff.groups.add(Group.objects.get(name="Staff"))
        self.client.force_login(staff)

        self.assertEqual(self.get_register().status_code, 403)
        self.assertEqual(
            self.client.get(
                reverse("sales:payment-update", args=[order.pk, payment.pk])
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("sales:payment-delete", args=[order.pk, payment.pk])
            ).status_code,
            403,
        )


class SalesCSVExportTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.admin = get_user_model().objects.create_superuser(
            username="sales-csv-admin",
            email="sales-csv@example.test",
            password="test-password",
        )
        self.client.force_login(self.admin)
        self.customer = Customer.objects.create(
            customer_name="CSV Customer",
            customer_phone="+255 700 333444",
        )
        self.other_customer = Customer.objects.create(
            customer_name="Other CSV Customer",
            customer_phone="+255 700 333445",
        )
        self.crop = Crop.objects.create(
            crop_name="CSV Maize",
            maturity_days=90,
            unit="kg",
        )

    def make_order(
        self,
        customer=None,
        order_date=date(2026, 6, 10),
        due_date=None,
        crop=None,
        quantity="1.00",
        unit_price="100.00",
    ):
        order = Order.objects.create(
            customer=customer or self.customer,
            order_date=order_date,
            payment_due_date=due_date,
        )
        OrderItem.objects.create(
            order=order,
            crop=crop or self.crop,
            quantity=Decimal(quantity),
            unit_price=Decimal(unit_price),
            unit="kg",
        )
        return order

    def make_payment(self, order, amount, payment_date):
        return Payment.objects.create(
            order=order,
            amount_paid=Decimal(amount),
            payment_date=payment_date,
        )

    def csv_rows(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        content = b"".join(
            chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
            for chunk in response.streaming_content
        )
        self.assertTrue(content.startswith(b"\xef\xbb\xbf"))
        return list(csv.DictReader(StringIO(content.decode("utf-8-sig"))))

    def test_order_export_reuses_filters_and_exports_all_pages_with_separate_item_rows(self):
        matching_orders = []
        for index in range(26):
            order = self.make_order(
                order_date=date(2025, 5, 10),
                due_date=date(2025, 6, 1),
            )
            if index == 0:
                OrderItem.objects.create(
                    order=order,
                    crop=self.crop,
                    quantity=Decimal("2.00"),
                    unit_price=Decimal("12.35"),
                    unit="kg",
                )
            self.make_payment(order, "10.00", date(2025, 5, 20))
            matching_orders.append(order)
        self.make_order(
            order_date=date(2025, 5, 11),
            customer=self.customer,
        )
        paid_order = self.make_order(order_date=date(2025, 5, 10))
        self.make_payment(paid_order, "100.00", date(2025, 5, 20))
        self.make_order(
            order_date=date(2025, 5, 10),
            customer=self.other_customer,
        )

        filters = {
            "start_date": "2025-05-10",
            "end_date": "2025-05-10",
            "customer": str(self.customer.pk),
            "payment": "partial",
        }
        page = self.client.get(reverse("sales:order-list"), filters)
        response = self.client.get(reverse("sales:order-export"), filters)
        rows = self.csv_rows(response)
        order_rows = [row for row in rows if row["record_type"] == "order"]
        item_rows = [row for row in rows if row["record_type"] == "item"]
        first_order = matching_orders[0]
        first_summary = next(row for row in order_rows if row["order_id"] == str(first_order.pk))
        first_items = [row for row in item_rows if row["order_id"] == str(first_order.pk)]

        self.assertEqual(len(page.context["orders"]), 25)
        self.assertTrue(response["Content-Disposition"].endswith(".csv\""))
        self.assertEqual(len(order_rows), 26)
        self.assertEqual(len(item_rows), 27)
        self.assertEqual(first_summary["payment_due_date"], "2025-06-01")
        self.assertEqual(Decimal(first_summary["total_amount"]), Decimal("125"))
        self.assertEqual(first_summary["total_paid"], "10.00")
        self.assertEqual(Decimal(first_summary["outstanding_balance"]), Decimal("115"))
        self.assertEqual(first_summary["payment_status"], "Partially paid")
        self.assertTrue(first_summary["created_date"])
        self.assertEqual(len(first_items), 2)
        self.assertEqual({row["total_amount"] for row in first_items}, {""})
        self.assertEqual(
            {Decimal(row["item_line_total"]) for row in first_items},
            {Decimal("100.00"), Decimal("25.00")},
        )

    def test_payment_register_export_respects_all_filters_and_totals_all_matching_payments(self):
        old_order = self.make_order(order_date=date(2012, 4, 5))
        matching = [
            self.make_payment(old_order, "0.10", date(2026, 6, 15))
            for _ in range(26)
        ]
        self.make_payment(old_order, "2.00", date(2026, 5, 31))
        self.make_payment(old_order, "3.00", date(2026, 7, 1))
        other_order = self.make_order(customer=self.other_customer, order_date=date(2026, 6, 10))
        self.make_payment(other_order, "4.00", date(2026, 6, 15))

        filters = {
            "period": "custom",
            "start_date": "2026-06-01",
            "end_date": "2026-06-30",
            "customer": str(self.customer.pk),
            "order": str(old_order.pk),
            "search": self.customer.customer_name,
        }
        page = self.client.get(reverse("sales:payment-register"), filters)
        response = self.client.get(reverse("sales:payment-register-export"), filters)
        rows = self.csv_rows(response)
        payment_rows = [row for row in rows if row["record_type"] == "payment"]
        total_row = next(row for row in rows if row["record_type"] == "total")

        self.assertEqual(len(page.context["payments"]), 25)
        self.assertEqual(len(payment_rows), 26)
        self.assertEqual(
            {row["payment_id"] for row in payment_rows},
            {str(payment.pk) for payment in matching},
        )
        self.assertTrue(all(row["order_reference"] == f"#{old_order.pk}" for row in payment_rows))
        self.assertTrue(all(row["payment_date"] == "2026-06-15" for row in payment_rows))
        self.assertTrue(all(row["created_date"] for row in payment_rows))
        self.assertEqual(Decimal(total_row["amount_paid"]), Decimal("2.60"))

    def test_report_export_uses_report_metrics_and_keeps_date_bases_distinct(self):
        period_order = self.make_order(
            order_date=date(2026, 6, 10),
            due_date=date(2026, 6, 5),
            quantity="2.00",
            unit_price="50.00",
        )
        old_order = self.make_order(order_date=date(2020, 1, 1), unit_price="10.00")
        self.make_payment(period_order, "25.00", date(2026, 6, 25))
        self.make_payment(period_order, "30.00", date(2026, 7, 1))
        self.make_payment(old_order, "40.00", date(2026, 6, 5))
        params = {
            "period": "custom",
            "start_date": "2026-06-01",
            "end_date": "2026-06-30",
        }

        page = self.client.get(reverse("sales:reports"), params)
        response = self.client.get(reverse("sales:report-export"), params)
        rows = self.csv_rows(response)
        summary = {row["metric"]: row["value"] for row in rows if row["record_type"] == "summary"}
        crop_rows = [row for row in rows if row["record_type"] == "crop"]
        monthly_rows = [row for row in rows if row["record_type"] == "monthly"]
        report = page.context["report"]

        self.assertIn("sales-report-2026-06-01-to-2026-06-30.csv", response["Content-Disposition"])
        self.assertEqual(
            (
                rows[0]["reporting_period_start"],
                rows[0]["reporting_period_end"],
            ),
            ("2026-06-01", "2026-06-30"),
        )
        self.assertEqual(summary["Total sales"], str(report.total_sales))
        self.assertEqual(summary["Order count"], str(report.order_count))
        self.assertEqual(summary["Average order value"], str(report.average_order_value))
        self.assertEqual(summary["Total collections"], str(report.collections_total))
        self.assertEqual(summary["Payment count"], str(report.payment_count))
        self.assertEqual(Decimal(summary["Current outstanding on period orders"]), Decimal("45.00"))
        self.assertEqual(Decimal(summary["Outstanding as of period end"]), Decimal("75.00"))
        self.assertEqual(Decimal(summary["Overdue as of period end"]), Decimal("75.00"))
        self.assertEqual(len(crop_rows), 1)
        self.assertEqual(crop_rows[0]["crop"], "CSV Maize")
        self.assertEqual(Decimal(crop_rows[0]["sales_value"]), Decimal("100.00"))
        self.assertEqual(len(monthly_rows), 1)
        self.assertEqual(monthly_rows[0]["month"], "2026-06-01")
        self.assertEqual(Decimal(monthly_rows[0]["sales"]), Decimal("100.00"))
        self.assertEqual(Decimal(monthly_rows[0]["collections"]), Decimal("65.00"))

    def test_permissions_and_payment_financial_columns_match_page_access(self):
        order = self.make_order()
        self.make_payment(order, "10.00", date(2026, 6, 15))
        staff = get_user_model().objects.create_user(
            username="sales-csv-staff",
            password="test-password",
        )
        staff.groups.add(Group.objects.get(name="Staff"))
        self.client.force_login(staff)

        order_rows = self.csv_rows(self.client.get(
            reverse("sales:order-export"),
            {
                "period": "custom",
                "start_date": "2026-06-01",
                "end_date": "2026-06-30",
            },
        ))
        report_rows = self.csv_rows(self.client.get(
            reverse("sales:report-export"),
            {"period": "custom", "start_date": "2026-06-01", "end_date": "2026-06-30"},
        ))
        order_headers = list(order_rows[0].keys())
        self.assertNotIn("total_paid", order_headers)
        self.assertNotIn("outstanding_balance", order_headers)
        self.assertNotIn("payment_status", order_headers)
        report_headers = list(report_rows[0].keys())
        self.assertNotIn("collections", report_headers)
        self.assertNotIn("Total collections", {row["metric"] for row in report_rows})
        self.assertEqual(
            self.client.get(reverse("sales:payment-register-export")).status_code,
            403,
        )

        no_permissions = get_user_model().objects.create_user(
            username="sales-csv-no-permissions",
            password="test-password",
        )
        self.client.force_login(no_permissions)
        for route in (
            "sales:order-export",
            "sales:payment-register-export",
            "sales:report-export",
        ):
            with self.subTest(route=route):
                self.assertEqual(self.client.get(reverse(route)).status_code, 403)

    def test_formula_text_is_protected_and_unicode_is_preserved(self):
        formula_customer = Customer.objects.create(
            customer_name='=HYPERLINK("https://example.test","Click")',
            customer_phone="+255 700 333446",
        )
        formula_crop = Crop.objects.create(
            crop_name="@SUM(1,1)",
            maturity_days=90,
            unit="kg",
        )
        unicode_crop = Crop.objects.create(
            crop_name="Café Maize",
            maturity_days=90,
            unit="kg",
        )
        order = self.make_order(
            customer=formula_customer,
            crop=formula_crop,
            unit_price="50.00",
        )
        OrderItem.objects.create(
            order=order,
            crop=unicode_crop,
            quantity=Decimal("1.00"),
            unit_price=Decimal("50.00"),
            unit="kg",
        )
        self.make_payment(order, "50.00", date(2026, 6, 15))
        period = {
            "period": "custom",
            "start_date": "2026-06-01",
            "end_date": "2026-06-30",
        }

        order_rows = self.csv_rows(self.client.get(
            reverse("sales:order-export"),
            period,
        ))
        payment_rows = self.csv_rows(
            self.client.get(reverse("sales:payment-register-export"), period)
        )
        report_rows = self.csv_rows(self.client.get(reverse("sales:report-export"), period))

        self.assertEqual(order_rows[0]["customer_name"], '\'=HYPERLINK("https://example.test","Click")')
        self.assertEqual(
            {row["item_crop"] for row in order_rows if row["record_type"] == "item"},
            {"'@SUM(1,1)", "Café Maize"},
        )
        self.assertEqual(payment_rows[0]["customer_name"], '\'=HYPERLINK("https://example.test","Click")')
        report_crops = {row["crop"] for row in report_rows if row["record_type"] == "crop"}
        self.assertEqual(report_crops, {"'@SUM(1,1)", "Café Maize"})
        self.assertEqual(Decimal(order_rows[0]["total_amount"]), Decimal("100.00"))
        self.assertEqual(Decimal(payment_rows[0]["amount_paid"]), Decimal("50.00"))

    def test_empty_and_invalid_exports_are_well_formed_and_reject_invalid_filters(self):
        order_response = self.client.get(reverse("sales:order-export"))
        self.assertEqual(self.csv_rows(order_response), [])
        self.assertIn("sales-orders-", order_response["Content-Disposition"])

        payment_response = self.client.get(reverse("sales:payment-register-export"))
        payment_rows = self.csv_rows(payment_response)
        self.assertEqual(len(payment_rows), 1)
        self.assertEqual(payment_rows[0]["record_type"], "total")
        self.assertEqual(Decimal(payment_rows[0]["amount_paid"]), Decimal("0.00"))

        report_response = self.client.get(
            reverse("sales:report-export"),
            {
                "period": "custom",
                "start_date": "2010-01-01",
                "end_date": "2010-01-02",
            },
        )
        report_rows = self.csv_rows(report_response)
        self.assertTrue(
            any(
                row["metric"] == "Total sales" and Decimal(row["value"]) == Decimal("0.00")
                for row in report_rows
            )
        )

        self.assertEqual(
            self.client.get(reverse("sales:order-export"), {"start_date": "not-a-date"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.get(
                reverse("sales:payment-register-export"),
                {"period": "custom", "start_date": "2026-01-01"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.get(
                reverse("sales:report-export"),
                {"period": "custom", "start_date": "2026-01-01"},
            ).status_code,
            400,
        )


class FinancialAuditTrailTests(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.admin = get_user_model().objects.create_superuser(
            username="financial-audit-admin",
            email="financial-audit@example.test",
            password="test-password",
        )
        self.client.force_login(self.admin)
        self.customer = Customer.objects.create(
            customer_name="Audit Customer",
            customer_phone="+255 700 444555",
        )
        self.field = Field.objects.create(
            field_name="Audit field",
            field_size=Decimal("1.00"),
        )
        self.crop = Crop.objects.create(
            crop_name="Audit crop",
            maturity_days=60,
            unit="kg",
        )
        planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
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

    def order_form_data(self):
        return {
            "customer": str(self.customer.pk),
            "order_date": "2026-03-01",
            "payment_due_date": "2026-03-31",
            "notes": "",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-harvest": str(self.harvest.pk),
            "items-0-quantity": "2.00",
            "items-0-unit_price": "50.00",
        }

    def make_order(self):
        order = Order.objects.create(
            customer=self.customer,
            order_date=date(2026, 3, 1),
            payment_due_date=date(2026, 3, 31),
        )
        OrderItem.objects.create(
            order=order,
            crop=self.crop,
            harvest=self.harvest,
            quantity=Decimal("2.00"),
            unit_price=Decimal("50.00"),
            unit="kg",
        )
        return order

    def test_audit_history_uses_reporting_periods_and_preserves_other_filters(self):
        order = self.make_order()
        entry_dates = (
            date(2025, 12, 31),
            date(2026, 1, 1),
            date(2026, 10, 1),
            date(2026, 11, 30),
            date(2026, 12, 1),
            date(2026, 12, 4),
            date(2026, 12, 5),
        )
        entries = {}
        for entry_date in entry_dates:
            entry = FinancialAuditLog.objects.create(
                actor=self.admin,
                actor_username=self.admin.username,
                action=FinancialAuditLog.ACTION_CREATED,
                record_type=FinancialAuditLog.RECORD_ORDER,
                record_identifier=str(order.pk),
                customer=self.customer,
                customer_identifier=str(self.customer.pk),
                order=order,
                order_identifier=str(order.pk),
                new_values={"audit_date": entry_date.isoformat()},
                description=f"Audit event on {entry_date.isoformat()}.",
            )
            FinancialAuditLog.objects.filter(pk=entry.pk).update(
                created_at=timezone.make_aware(datetime(
                    entry_date.year,
                    entry_date.month,
                    entry_date.day,
                    12,
                )),
            )
            entries[entry_date] = entry

        periods = {
            "this_month": {
                date(2026, 12, 1),
                date(2026, 12, 4),
            },
            "previous_month": {date(2026, 11, 30)},
            "this_quarter": {
                date(2026, 10, 1),
                date(2026, 11, 30),
                date(2026, 12, 1),
                date(2026, 12, 4),
            },
            "this_year": {
                date(2026, 1, 1),
                date(2026, 10, 1),
                date(2026, 11, 30),
                date(2026, 12, 1),
                date(2026, 12, 4),
            },
            "previous_year": {date(2025, 12, 31)},
        }

        with patch("apps.sales.views.timezone.localdate", return_value=date(2026, 12, 4)):
            default_response = self.client.get(reverse("sales:financial-audit"))
            self.assertEqual(default_response.context["selected_period"], "this_month")
            self.assertEqual(
                set(default_response.context["audit_entries"]),
                {entries[day] for day in periods["this_month"]},
            )
            self.assertContains(default_response, "Showing December 1, 2026 – December 4, 2026")
            self.assertContains(default_response, 'id="custom-period-fields" hidden')

            for period, expected_dates in periods.items():
                with self.subTest(period=period):
                    response = self.client.get(
                        reverse("sales:financial-audit"),
                        {
                            "period": period,
                            "action": FinancialAuditLog.ACTION_CREATED,
                            "record_type": FinancialAuditLog.RECORD_ORDER,
                            "customer": str(self.customer.pk),
                            "order_identifier": str(order.pk),
                        },
                    )
                    self.assertEqual(
                        set(response.context["audit_entries"]),
                        {entries[day] for day in expected_dates},
                    )

        custom_response = self.client.get(
            reverse("sales:financial-audit"),
            {
                "period": "custom",
                "start_date": "2026-11-30",
                "end_date": "2026-12-01",
                "action": FinancialAuditLog.ACTION_CREATED,
                "record_type": FinancialAuditLog.RECORD_ORDER,
                "customer": str(self.customer.pk),
                "order_identifier": str(order.pk),
            },
        )
        self.assertNotContains(custom_response, 'id="custom-period-fields" hidden')
        self.assertContains(custom_response, 'value="2026-11-30"')
        self.assertContains(custom_response, "Showing November 30, 2026 – December 1, 2026")
        self.assertEqual(
            set(custom_response.context["audit_entries"]),
            {entries[date(2026, 11, 30)], entries[date(2026, 12, 1)]},
        )

    def test_custom_audit_period_requires_both_valid_ordered_dates(self):
        response = self.client.get(
            reverse("sales:financial-audit"),
            {"period": "custom", "start_date": "2026-01-01"},
        )

        self.assertEqual(list(response.context["audit_entries"]), [])
        self.assertContains(response, "Enter an end date for the custom period.")

    def test_audit_values_render_orders_and_payment_lifecycle_readably(self):
        order = self.make_order()
        common = {
            "actor": self.admin,
            "actor_username": self.admin.username,
            "record_identifier": str(order.pk),
            "customer": self.customer,
            "customer_identifier": str(self.customer.pk),
            "order": order,
            "order_identifier": str(order.pk),
            "description": "Audit presentation test.",
        }
        FinancialAuditLog.objects.create(
            **common,
            action=FinancialAuditLog.ACTION_CREATED,
            record_type=FinancialAuditLog.RECORD_ORDER,
            previous_values={},
            new_values={
                "customer_id": self.customer.pk,
                "customer_name": "Dama Supermarket",
                "order_date": "2026-11-05",
                "payment_due_date": "2026-12-05",
                "total_amount": "1000000.0000",
                "items": [{
                    "id": 7,
                    "crop_id": self.crop.pk,
                    "crop_name": "Butternut",
                    "harvest_id": self.harvest.pk,
                    "quantity": "2000.00",
                    "unit": "kg",
                    "unit_price": "500.00",
                    "line_total": "1000000.0000",
                }],
            },
        )

        payment_events = (
            (
                FinancialAuditLog.ACTION_CREATED,
                None,
                {"amount_paid": "1000.00", "payment_date": "2026-11-05"},
            ),
            (
                FinancialAuditLog.ACTION_UPDATED,
                {"amount_paid": "1000.00", "payment_date": "2026-11-05"},
                {"amount_paid": "1200.00", "payment_date": "2026-11-06"},
            ),
            (
                FinancialAuditLog.ACTION_DELETED,
                {"amount_paid": "1200.00", "payment_date": "2026-11-06"},
                None,
            ),
        )
        for index, (action, previous_values, new_values) in enumerate(payment_events, start=1):
            FinancialAuditLog.objects.create(
                **{**common, "record_identifier": str(index)},
                action=action,
                record_type=FinancialAuditLog.RECORD_PAYMENT,
                previous_values=previous_values if previous_values is not None else {},
                new_values=new_values if new_values is not None else {},
            )

        response = self.client.get(reverse("sales:financial-audit"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f"created order #{order.pk} for Dama Supermarket")
        self.assertContains(response, "recorded a payment of TSh 1,000 on order")
        self.assertContains(response, "corrected a payment on order")
        self.assertContains(response, "removed a payment of TSh 1,200 from order")
        self.assertContains(response, "TSh 1,000 received")
        self.assertContains(response, "+TSh 200 received")
        self.assertContains(response, "TSh 1,200 taken off")
        self.assertContains(response, "Order total TSh 1,000,000")
        self.assertContains(response, "5 November 2026")
        self.assertContains(response, "5 December 2026")
        self.assertContains(response, "6 November 2026")
        self.assertContains(response, "Butternut")
        self.assertContains(response, "2,000 kg")
        self.assertContains(response, "TSh 500")
        self.assertContains(response, "Today")
        self.assertNotContains(response, "crop_id")
        self.assertNotContains(response, "'items':")
        self.assertNotContains(response, "harvest_id")

    def test_audit_presentation_handles_empty_and_unexpected_values(self):
        order = self.make_order()
        FinancialAuditLog.objects.create(
            actor=self.admin,
            actor_username=self.admin.username,
            action=FinancialAuditLog.ACTION_UPDATED,
            record_type=FinancialAuditLog.RECORD_ORDER,
            record_identifier=str(order.pk),
            customer=self.customer,
            customer_identifier=str(self.customer.pk),
            order=order,
            order_identifier=str(order.pk),
            description="Unexpected legacy fields.",
            previous_values=None,
            new_values={
                "empty_value": "",
                "null_value": None,
                "order_date": "not-a-date",
                "hidden_id": 12,
                "nested": {"display_name": "Readable", "internal_id": 13},
                "items": [{"crop_name": "Legacy crop", "quantity": None, "unit": "kg"}],
            },
        )

        response = self.client.get(reverse("sales:financial-audit"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Not set")
        self.assertContains(response, "not-a-date")
        self.assertContains(response, "Display name: Readable")
        self.assertContains(response, "Legacy crop")
        self.assertContains(response, "Not recorded")
        self.assertNotContains(response, "hidden_id")
        self.assertNotContains(response, "internal_id")
        self.assertNotContains(response, "'order_date':")

    def test_audit_pagination_keeps_active_filters(self):
        for index in range(51):
            FinancialAuditLog.objects.create(
                actor=self.admin,
                actor_username=self.admin.username,
                action=FinancialAuditLog.ACTION_CREATED,
                record_type=FinancialAuditLog.RECORD_ORDER,
                record_identifier=str(index + 1),
                description=f"Created order #{index + 1}.",
                new_values={"order_date": "2026-12-01"},
            )

        response = self.client.get(
            reverse("sales:financial-audit"),
            {"action": FinancialAuditLog.ACTION_CREATED, "page": "2"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertEqual(len(response.context["audit_entries"]), 1)
        self.assertContains(response, "action=created&amp;page=1")

    def test_order_creation_and_edit_audit_order_items_and_due_date(self):
        response = self.client.post(
            reverse("sales:order-create"),
            self.order_form_data(),
        )
        order = Order.objects.get()
        created = FinancialAuditLog.objects.get(
            record_type=FinancialAuditLog.RECORD_ORDER,
            record_identifier=str(order.pk),
            action=FinancialAuditLog.ACTION_CREATED,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(created.actor, self.admin)
        self.assertEqual(created.customer, self.customer)
        self.assertEqual(created.order_identifier, str(order.pk))
        self.assertEqual(created.previous_values, {})
        self.assertEqual(created.new_values["payment_due_date"], "2026-03-31")
        self.assertEqual(created.new_values["total_amount"], "100.00")
        self.assertEqual(created.new_values["items"][0]["unit_price"], "50.00")

        item = order.items.get()
        response = self.client.post(
            reverse("sales:order-update", args=[order.pk]),
            {
                **self.order_form_data(),
                "order_date": "2026-03-02",
                "payment_due_date": "2026-04-15",
                "items-TOTAL_FORMS": "1",
                "items-INITIAL_FORMS": "1",
                "items-0-id": str(item.pk),
                "items-0-quantity": "1.00",
                "items-0-unit_price": "62.50",
            },
        )
        updated = FinancialAuditLog.objects.get(
            record_type=FinancialAuditLog.RECORD_ORDER,
            record_identifier=str(order.pk),
            action=FinancialAuditLog.ACTION_UPDATED,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(updated.previous_values["order_date"], "2026-03-01")
        self.assertEqual(updated.new_values["order_date"], "2026-03-02")
        self.assertEqual(updated.previous_values["payment_due_date"], "2026-03-31")
        self.assertEqual(updated.new_values["payment_due_date"], "2026-04-15")
        self.assertEqual(updated.previous_values["items"][0]["quantity"], "2.00")
        self.assertEqual(updated.new_values["items"][0]["quantity"], "1.00")
        self.assertEqual(updated.new_values["items"][0]["unit_price"], "62.50")

    def test_payment_creation_update_and_deletion_preserve_before_and_after_values(self):
        order = self.make_order()
        create_response = self.client.post(
            reverse("sales:payment-create", args=[order.pk]),
            {"amount_paid": "50.00", "payment_date": "2026-03-10"},
        )
        payment = Payment.objects.get(order=order)
        created = FinancialAuditLog.objects.get(
            record_type=FinancialAuditLog.RECORD_PAYMENT,
            record_identifier=str(payment.pk),
            action=FinancialAuditLog.ACTION_CREATED,
        )
        self.assertEqual(create_response.status_code, 302)
        self.assertEqual(created.new_values, {
            "amount_paid": "50.00",
            "payment_date": "2026-03-10",
        })

        update_response = self.client.post(
            reverse("sales:payment-update", args=[order.pk, payment.pk]),
            {"amount_paid": "60.00", "payment_date": "2026-03-11"},
        )
        updated = FinancialAuditLog.objects.get(
            record_type=FinancialAuditLog.RECORD_PAYMENT,
            record_identifier=str(payment.pk),
            action=FinancialAuditLog.ACTION_UPDATED,
        )
        self.assertEqual(update_response.status_code, 302)
        self.assertEqual(updated.previous_values, {
            "amount_paid": "50.00",
            "payment_date": "2026-03-10",
        })
        self.assertEqual(updated.new_values, {
            "amount_paid": "60.00",
            "payment_date": "2026-03-11",
        })

        delete_response = self.client.post(
            reverse("sales:payment-delete", args=[order.pk, payment.pk]),
        )
        deleted = FinancialAuditLog.objects.get(
            record_type=FinancialAuditLog.RECORD_PAYMENT,
            record_identifier=str(payment.pk),
            action=FinancialAuditLog.ACTION_DELETED,
        )
        self.assertEqual(delete_response.status_code, 302)
        self.assertFalse(Payment.objects.filter(pk=payment.pk).exists())
        self.assertEqual(deleted.order, order)
        self.assertEqual(deleted.order_identifier, str(order.pk))
        self.assertEqual(deleted.previous_values["amount_paid"], "60.00")

    def test_order_deletion_retains_audit_after_original_order_is_gone(self):
        order = self.make_order()
        response = self.client.post(reverse("sales:order-delete", args=[order.pk]))

        deleted = FinancialAuditLog.objects.get(
            record_type=FinancialAuditLog.RECORD_ORDER,
            record_identifier=str(order.pk),
            action=FinancialAuditLog.ACTION_DELETED,
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Order.objects.filter(pk=order.pk).exists())
        self.assertIsNone(deleted.order)
        self.assertEqual(deleted.order_identifier, str(order.pk))
        self.assertEqual(deleted.customer, self.customer)
        self.assertEqual(deleted.previous_values["total_amount"], "100.00")
        self.assertEqual(len(deleted.previous_values["items"]), 1)

    def test_order_with_payment_cannot_be_deleted_or_logged_as_deleted(self):
        order = self.make_order()
        Payment.objects.create(
            order=order,
            amount_paid=Decimal("10.00"),
            payment_date=date(2026, 3, 10),
        )

        response = self.client.post(reverse("sales:order-delete", args=[order.pk]))

        self.assertEqual(response.status_code, 409)
        self.assertTrue(Order.objects.filter(pk=order.pk).exists())
        self.assertFalse(FinancialAuditLog.objects.filter(
            record_identifier=str(order.pk),
            action=FinancialAuditLog.ACTION_DELETED,
        ).exists())

    def test_audit_failure_rolls_back_order_and_payment_creation(self):
        with patch(
            "apps.sales.views.record_financial_audit",
            side_effect=RuntimeError("audit write failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    reverse("sales:order-create"),
                    self.order_form_data(),
                )
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)
        self.assertEqual(FinancialAuditLog.objects.count(), 0)

        order = self.make_order()
        with patch(
            "apps.sales.views.record_financial_audit",
            side_effect=RuntimeError("audit write failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    reverse("sales:payment-create", args=[order.pk]),
                    {"amount_paid": "50.00", "payment_date": "2026-03-10"},
                )
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(FinancialAuditLog.objects.count(), 0)

        payment_response = self.client.post(
            reverse("sales:payment-create", args=[order.pk]),
            {"amount_paid": "50.00", "payment_date": "2026-03-10"},
        )
        payment = Payment.objects.get(order=order)
        self.assertEqual(payment_response.status_code, 302)
        with patch(
            "apps.sales.views.record_financial_audit",
            side_effect=RuntimeError("audit write failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    reverse("sales:payment-update", args=[order.pk, payment.pk]),
                    {"amount_paid": "60.00", "payment_date": "2026-03-11"},
                )
        payment.refresh_from_db()
        self.assertEqual(payment.amount_paid, Decimal("50.00"))
        self.assertEqual(payment.payment_date, date(2026, 3, 10))
        with patch(
            "apps.sales.views.record_financial_audit",
            side_effect=RuntimeError("audit write failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    reverse("sales:payment-delete", args=[order.pk, payment.pk]),
                )
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())
        self.assertEqual(FinancialAuditLog.objects.count(), 1)

    def test_failed_order_delete_rolls_back_order_and_audit_entry(self):
        order = self.make_order()
        with patch(
            "apps.sales.views.record_financial_audit",
            side_effect=RuntimeError("audit write failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("sales:order-delete", args=[order.pk]))

        self.assertTrue(Order.objects.filter(pk=order.pk).exists())
        self.assertEqual(FinancialAuditLog.objects.count(), 0)

    def test_audit_history_permissions_filters_and_immutability(self):
        order = self.make_order()
        entry = FinancialAuditLog.objects.create(
            actor=self.admin,
            actor_username=self.admin.username,
            action=FinancialAuditLog.ACTION_CREATED,
            record_type=FinancialAuditLog.RECORD_ORDER,
            record_identifier=str(order.pk),
            customer=self.customer,
            customer_identifier=str(self.customer.pk),
            order=order,
            order_identifier=str(order.pk),
            new_values={"total_amount": "100.00"},
            description=f"Created sales order #{order.pk}.",
        )

        history_response = self.client.get(reverse("sales:financial-audit"))
        filtered_response = self.client.get(
            reverse("sales:financial-audit"),
            {
                "action": FinancialAuditLog.ACTION_CREATED,
                "record_type": FinancialAuditLog.RECORD_ORDER,
                "customer": str(self.customer.pk),
                "order_identifier": str(order.pk),
            },
        )
        self.assertEqual(history_response.status_code, 200)
        self.assertContains(history_response, self.admin.username)
        self.assertContains(history_response, self.customer.customer_name)
        self.assertEqual(list(filtered_response.context["audit_entries"]), [entry])

        sales_manager = get_user_model().objects.create_user(
            username="audit-sales-manager",
            password="test-password",
        )
        sales_manager.groups.add(Group.objects.get(name="Sales Manager"))
        self.client.force_login(sales_manager)
        self.assertEqual(self.client.get(reverse("sales:financial-audit")).status_code, 200)

        staff = get_user_model().objects.create_user(
            username="audit-staff",
            password="test-password",
        )
        staff.groups.add(Group.objects.get(name="Staff"))
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("sales:financial-audit")).status_code, 403)

        self.client.force_login(self.admin)
        entry.description = "Attempted alteration"
        with self.assertRaises(ValidationError):
            entry.save()
        with self.assertRaises(ValidationError):
            entry.delete()
