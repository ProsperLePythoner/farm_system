"""Regression tests for order totals, harvest-linked items, and protection rules."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.core.management import call_command
from django.contrib.auth.models import Group

from apps.crops.models import Crop, Field, Planting
from apps.customers.models import Customer
from apps.harvests.models import Harvest

from .models import Order, OrderItem, Payment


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

        response = self.client.get(reverse("sales:order-list"))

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
        old = self.make_order(self.customer_a, date(2020, 12, 31))
        new = self.make_order(self.customer_a, date(2025, 1, 1))

        response = self.client.get(
            reverse("sales:order-list"),
            {"start_date": "2025-01-01"},
        )

        self.assertEqual(self.order_ids(response), {new.pk})
        self.assertNotIn(old.pk, self.order_ids(response))

    def test_end_date_only_filtering(self):
        old = self.make_order(self.customer_a, date(2021, 6, 1))
        new = self.make_order(self.customer_a, date(2026, 6, 1))

        response = self.client.get(
            reverse("sales:order-list"),
            {"end_date": "2021-06-01"},
        )

        self.assertEqual(self.order_ids(response), {old.pk})
        self.assertNotIn(new.pk, self.order_ids(response))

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
            {"customer": str(self.customer_a.pk)},
        )

        self.assertEqual(self.order_ids(response), {a_order.pk})
        self.assertNotIn(b_order.pk, self.order_ids(response))

    def test_payment_status_filters(self):
        unpaid = self.make_order(self.customer_a, date(2024, 1, 1))
        partial = self.make_order(self.customer_a, date(2024, 1, 2), paid=Decimal("40.00"))
        paid = self.make_order(self.customer_a, date(2024, 1, 3), paid=Decimal("100.00"))

        unpaid_response = self.client.get(reverse("sales:order-list"), {"payment": "unpaid"})
        partial_response = self.client.get(reverse("sales:order-list"), {"payment": "partial"})
        paid_response = self.client.get(reverse("sales:order-list"), {"payment": "paid"})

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
                "start_date": "2021-01-01",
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
                "start_date": "2021-01-01",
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
            {"payment": "paid"},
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
            {"start_date": "2018-01-01", "end_date": "2018-12-31"},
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
        list_response = self.client.get(reverse("sales:order-list"))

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
