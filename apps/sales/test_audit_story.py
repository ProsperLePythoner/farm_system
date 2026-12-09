"""Tests for the plain-language audit stories shown on the Financial History page."""

from types import SimpleNamespace

from django.test import SimpleTestCase

from .audit_story import build_audit_story, money, quantity
from .models import FinancialAuditLog


def fake_entry(**overrides):
    values = {
        "action": FinancialAuditLog.ACTION_UPDATED,
        "record_type": FinancialAuditLog.RECORD_ORDER,
        "actor_username": "amina",
        "record_identifier": "12",
        "order_identifier": "12",
        "order_id": None,
        "customer_id": 1,
        "customer_identifier": "1",
        "customer": SimpleNamespace(customer_name="Dama Supermarket"),
        "previous_values": {},
        "new_values": {},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class FormattingTests(SimpleTestCase):
    def test_money_drops_pointless_decimals(self):
        self.assertEqual(money("1000000.0000"), "TSh 1,000,000")
        self.assertEqual(money("62.50"), "TSh 62.50")
        self.assertEqual(money(None), "Not recorded")

    def test_quantity_trims_zeros(self):
        self.assertEqual(quantity("2000.00", "kg"), "2,000 kg")
        self.assertEqual(quantity("2.50", "kg"), "2.5 kg")
        self.assertEqual(quantity(None, "kg"), "Not recorded")


class StoryTests(SimpleTestCase):
    def test_order_edit_shows_field_and_item_differences_and_total_effect(self):
        story = build_audit_story(fake_entry(
            previous_values={
                "total_amount": "100.00",
                "payment_due_date": "2026-03-31",
                "items": [{
                    "id": 1, "crop_name": "Maize", "quantity": "2.00", "unit": "kg",
                    "unit_price": "50.00", "line_total": "100.00",
                }],
            },
            new_values={
                "total_amount": "163.00",
                "payment_due_date": "2026-04-15",
                "items": [
                    {"id": 1, "crop_name": "Maize", "quantity": "1.00", "unit": "kg",
                     "unit_price": "63.00", "line_total": "63.00"},
                    {"id": 2, "crop_name": "Beans", "quantity": "1.00", "unit": "kg",
                     "unit_price": "100.00", "line_total": "100.00"},
                ],
            },
        ))

        self.assertEqual(story["kind"], "changed")
        self.assertEqual(story["headline"], "edited order #12 for Dama Supermarket")
        labels = {c["label"]: (c["before"], c["after"]) for c in story["changes"]}
        self.assertEqual(labels["Order total"], ("TSh 100", "TSh 163"))
        self.assertEqual(
            labels["Payment due date"], ("31 March 2026", "15 April 2026")
        )
        statuses = {i["crop"]: i["status"] for i in story["item_changes"]}
        self.assertEqual(statuses, {"Maize": "changed", "Beans": "added"})
        self.assertEqual(story["money"]["text"], "Order total +TSh 63")

    def test_payment_correction_reports_the_net_money_effect(self):
        story = build_audit_story(fake_entry(
            record_type=FinancialAuditLog.RECORD_PAYMENT,
            previous_values={"amount_paid": "1000.00"},
            new_values={"amount_paid": "600.00"},
        ))

        self.assertEqual(story["headline"], "corrected a payment on order #12 for Dama Supermarket")
        self.assertEqual(story["money"], {"tone": "out", "text": "\u2212TSh 400 received"})

    def test_legacy_or_broken_values_never_raise(self):
        for action in (
            FinancialAuditLog.ACTION_CREATED,
            FinancialAuditLog.ACTION_UPDATED,
            FinancialAuditLog.ACTION_DELETED,
        ):
            for record_type in (FinancialAuditLog.RECORD_ORDER, FinancialAuditLog.RECORD_PAYMENT):
                with self.subTest(action=action, record_type=record_type):
                    story = build_audit_story(fake_entry(
                        action=action,
                        record_type=record_type,
                        customer_id=None,
                        customer=None,
                        customer_identifier="",
                        previous_values=None,
                        new_values={"amount_paid": "abc", "items": "not a list", "x": {"a": 1}},
                    ))
                    self.assertTrue(story["headline"])
