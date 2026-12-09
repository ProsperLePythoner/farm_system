"""Tests for audit finding 3: a harvest can never be oversold or edited below sales."""

from decimal import Decimal

from django.urls import reverse

from apps.harvests.models import Harvest

from .forms import OrderItemForm
from .models import Order, OrderItem
from .test_order_edit_guard import SalesEditAndDigestBase


class OversellTests(SalesEditAndDigestBase):
    """The shared setup creates one harvest of 100 kg."""

    def create_order(self, quantity):
        return self.client.post(
            reverse("sales:order-create"),
            self.form_data(quantity=quantity, unit_price="50.00"),
        )

    def test_sales_up_to_the_harvested_quantity_are_allowed(self):
        self.assertEqual(self.create_order("60.00").status_code, 302)
        self.assertEqual(self.create_order("40.00").status_code, 302)
        self.assertEqual(Order.objects.count(), 2)

    def test_selling_more_than_is_left_is_rejected_with_a_clear_message(self):
        self.create_order("60.00")

        response = self.create_order("50.00")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Only 40 kg of this harvest")
        self.assertEqual(Order.objects.count(), 1)

    def test_two_lines_of_one_order_are_added_together(self):
        data = self.form_data(quantity="60.00", unit_price="50.00")
        data.update({
            "items-TOTAL_FORMS": "2",
            "items-1-harvest": str(self.harvest.pk),
            "items-1-quantity": "50.00",
            "items-1-unit_price": "50.00",
        })

        response = self.client.post(reverse("sales:order-create"), data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)

    def test_editing_an_order_does_not_count_its_own_lines_twice(self):
        order, item = self.make_order()  # 2 kg
        item.quantity = Decimal("60.00")
        item.save()

        allowed = self.edit_order(order, item, quantity="100.00", unit_price="50.00")
        self.assertEqual(allowed.status_code, 302)

        refused = self.edit_order(order, item, quantity="100.01", unit_price="50.00")
        self.assertEqual(refused.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.quantity, Decimal("100.00"))

    def test_dropdown_shows_what_is_left_and_marks_sold_out_harvests(self):
        self.create_order("60.00")
        label = OrderItemForm().fields["harvest"].label_from_instance(
            OrderItemForm().fields["harvest"].queryset.get(pk=self.harvest.pk)
        )
        self.assertIn("40 kg left", label)

        self.create_order("40.00")
        label = OrderItemForm().fields["harvest"].label_from_instance(
            OrderItemForm().fields["harvest"].queryset.get(pk=self.harvest.pk)
        )
        self.assertIn("sold out", label)


class HarvestEditBelowSoldTests(SalesEditAndDigestBase):
    def sell(self, quantity):
        OrderItem.objects.create(
            order=Order.objects.create(customer=self.customer, order_date="2026-03-01"),
            crop=self.crop,
            harvest=self.harvest,
            quantity=Decimal(quantity),
            unit_price=Decimal("50.00"),
            unit="kg",
        )

    def edit_harvest(self, quantity):
        return self.client.post(
            reverse("harvests:harvest-update", args=[self.harvest.pk]),
            {
                "harvesting_date": "2026-02-01",
                "quantity_harvested": quantity,
                "notes": "",
            },
        )

    def test_quantity_cannot_be_lowered_below_what_was_sold(self):
        self.sell("70.00")

        response = self.edit_harvest("60.00")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already been")
        self.harvest.refresh_from_db()
        self.assertEqual(self.harvest.quantity_harvested, Decimal("100.00"))

    def test_quantity_can_be_lowered_to_exactly_what_was_sold(self):
        self.sell("70.00")

        response = self.edit_harvest("70.00")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Harvest.objects.get().quantity_harvested, Decimal("70.00"))

    def test_unsold_harvest_can_be_edited_freely(self):
        self.assertEqual(self.edit_harvest("5.00").status_code, 302)
