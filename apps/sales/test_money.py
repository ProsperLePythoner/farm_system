"""Tests for the TSh money rules: whole-shilling rounding and the 50 TSh minimum."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from .forms import PaymentForm
from .models import OrderItem
from .money import is_whole_shilling, round_tsh


class RoundingTests(SimpleTestCase):
    def test_line_total_rounds_to_whole_shilling(self):
        # 3.33 x 1.11 = 3.6963 -> TSh 4, and a payment of 4 can settle it exactly.
        item = OrderItem(quantity=Decimal("3.33"), unit_price=Decimal("1.11"))
        self.assertEqual(item.line_total, Decimal("4"))

    def test_halves_round_up(self):
        self.assertEqual(round_tsh(Decimal("2.5")), Decimal("3"))
        self.assertEqual(round_tsh(Decimal("2.49")), Decimal("2"))

    def test_whole_shilling_check(self):
        self.assertTrue(is_whole_shilling(Decimal("100.00")))
        self.assertFalse(is_whole_shilling(Decimal("100.50")))


class PaymentRuleTests(SimpleTestCase):
    def _form(self, amount, balance):
        order = SimpleNamespace(outstanding_balance=Decimal(balance))
        return PaymentForm(
            {"amount_paid": str(amount), "payment_date": date.today().isoformat()},
            order=order,
        )

    def test_below_minimum_is_rejected(self):
        form = self._form(30, 1000)
        self.assertFalse(form.is_valid())
        self.assertIn("amount_paid", form.errors)

    def test_below_minimum_allowed_when_it_clears_the_balance(self):
        self.assertTrue(self._form(30, 30).is_valid())

    def test_fractional_shillings_are_rejected(self):
        self.assertFalse(self._form("100.50", 1000).is_valid())

    def test_exactly_fifty_is_accepted(self):
        self.assertTrue(self._form(50, 1000).is_valid())

    def test_overpayment_is_still_rejected(self):
        self.assertFalse(self._form(1500, 1000).is_valid())
