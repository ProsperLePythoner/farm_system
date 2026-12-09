"""Tests for findings 10, 17, 20 (planting outcomes) and 22 (case-insensitive names, customers)."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.customers.forms import CustomerForm
from apps.customers.models import Customer
from apps.dashboard.services import harvest_section
from apps.harvests.models import Harvest

from .forms import CropForm, FieldForm
from .models import Crop, Field, Planting


class PlantingOutcomeBase(TestCase):
    def setUp(self):
        call_command("setup_roles")
        self.admin = get_user_model().objects.create_superuser(
            "outcome-admin", "outcome@example.test", "pw-12345-pw"
        )
        self.client.force_login(self.admin)
        self.today = timezone.localdate()
        self.crop = Crop.objects.create(crop_name="Maize", maturity_days=10, unit="kg")
        self.field = Field.objects.create(field_name="Block A", field_size=Decimal("1.00"))

    def planting(self, days_ago):
        return Planting.objects.create(
            crop=self.crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("10.00"),
            planting_date=self.today - timedelta(days=days_ago),
        )

    def harvest(self, planting, days_ago):
        return Harvest.objects.create(
            planting=planting,
            harvesting_date=self.today - timedelta(days=days_ago),
            quantity_harvested=Decimal("5.00"),
            unit="kg",
        )


class PlantingOutcomeTests(PlantingOutcomeBase):
    def test_cannot_mark_fully_harvested_without_any_harvest(self):
        planting = self.planting(60)

        response = self.client.post(reverse("crops:planting-complete", args=[planting.pk]), follow=True)

        planting.refresh_from_db()
        self.assertFalse(planting.harvest_complete)
        self.assertContains(response, "Record at least one harvest")

    def test_can_mark_fully_harvested_once_something_was_harvested(self):
        planting = self.planting(60)
        self.harvest(planting, 40)

        self.client.post(reverse("crops:planting-complete", args=[planting.pk]))

        planting.refresh_from_db()
        self.assertTrue(planting.harvest_complete)

    def test_failed_crop_can_be_marked_abandoned(self):
        planting = self.planting(60)

        self.client.post(reverse("crops:planting-abandon", args=[planting.pk]))

        planting.refresh_from_db()
        self.assertTrue(planting.abandoned)
        self.assertEqual(planting.status, "abandoned")
        self.assertEqual(planting.status_label, "Abandoned / failed")

    def test_planting_with_harvests_cannot_be_called_a_failure(self):
        planting = self.planting(60)
        self.harvest(planting, 40)

        self.client.post(reverse("crops:planting-abandon", args=[planting.pk]))

        planting.refresh_from_db()
        self.assertFalse(planting.abandoned)

    def test_no_harvests_can_be_recorded_for_an_abandoned_planting(self):
        planting = self.planting(60)
        Planting.objects.filter(pk=planting.pk).update(abandoned=True)

        response = self.client.get(reverse("harvests:harvest-create", args=[planting.pk]))

        self.assertEqual(response.status_code, 302)

    def test_edit_form_cannot_bypass_the_harvest_requirement(self):
        planting = self.planting(60)
        response = self.client.post(
            reverse("crops:planting-update", args=[planting.pk]),
            {
                "crop": self.crop.pk,
                "field": self.field.pk,
                "planting_qty_unit": "seeds",
                "quantity_planted": "10.00",
                "planting_date": planting.planting_date.isoformat(),
                "notes": "",
                "harvest_complete": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        planting.refresh_from_db()
        self.assertFalse(planting.harvest_complete)


class FinishedPlantingsLeaveTheDigestTests(PlantingOutcomeBase):
    def names(self, section):
        return {item.planting.pk for item in section.open + section.soon + section.missed}

    def test_complete_and_abandoned_plantings_are_not_reported(self):
        # Planted 12 days ago with 10 days to maturity: the window is open now.
        open_one = self.planting(12)
        completed = self.planting(12)
        self.harvest(completed, 1)
        Planting.objects.filter(pk=completed.pk).update(harvest_complete=True)
        abandoned = self.planting(12)
        Planting.objects.filter(pk=abandoned.pk).update(abandoned=True)

        section = harvest_section(self.today)

        self.assertEqual(self.names(section), {open_one.pk})


class CropTimelineTests(PlantingOutcomeBase):
    def test_partial_planting_past_its_window_never_shows_negative_days(self):
        planting = self.planting(40)  # window was days 30-28 ago
        self.harvest(planting, 30)

        response = self.client.get(reverse("crops:field-board"))

        self.assertContains(response, "Window closed 28 days ago, mark complete if done")
        self.assertNotContains(response, "Opens in -")


class CaseInsensitiveNameTests(TestCase):
    def setUp(self):
        Crop.objects.create(crop_name="Tomatoes", maturity_days=60, unit="kg")
        Field.objects.create(field_name="Block A", field_size=Decimal("1.00"))

    def crop_form(self, name):
        return CropForm({"crop_name": name, "maturity_days": 60, "unit": "kg", "description": ""})

    def test_crop_names_differing_only_by_case_or_spacing_are_duplicates(self):
        for name in ("tomatoes", "TOMATOES", "  Tomatoes ", "Tomatoes"):
            with self.subTest(name=name):
                self.assertFalse(self.crop_form(name).is_valid())
        self.assertTrue(self.crop_form("Tomatoes Cherry").is_valid())

    def test_field_names_differing_only_by_case_or_spacing_are_duplicates(self):
        for name in ("block a", "BLOCK  A", " Block A "):
            with self.subTest(name=name):
                form = FieldForm({"field_name": name, "field_size": "2.00", "notes": ""})
                self.assertFalse(form.is_valid())

    def test_database_enforces_it_too(self):
        from django.db import IntegrityError, transaction

        with self.assertRaises(IntegrityError), transaction.atomic():
            Crop.objects.create(crop_name="TOMATOES", maturity_days=5, unit="kg")


class CustomerChecksTests(TestCase):
    def setUp(self):
        self.existing = Customer.objects.create(customer_name="Mama Sons", customer_phone="0712 345 678")

    def form(self, name, phone, instance=None):
        return CustomerForm(
            {"customer_name": name, "customer_phone": phone, "customer_location": "", "notes": ""},
            instance=instance,
        )

    def test_same_name_and_same_phone_in_another_format_is_a_duplicate(self):
        self.assertFalse(self.form("mama  sons", "+255 712 345 678").is_valid())

    def test_same_name_with_a_different_phone_is_allowed(self):
        self.assertTrue(self.form("Mama Sons", "0755 111 222").is_valid())

    def test_editing_a_customer_is_not_a_duplicate_of_itself(self):
        self.assertTrue(self.form("Mama Sons", "0712345678", instance=self.existing).is_valid())

    def test_phone_must_look_like_a_phone_number(self):
        for phone in ("abc", "12345", "0712-345-678 ext 5", "1" * 20):
            with self.subTest(phone=phone):
                self.assertFalse(self.form("New Person", phone).is_valid())
        for phone in ("0712 345 678", "+255 712 345 678", "(022) 123-4567"):
            with self.subTest(phone=phone):
                self.assertTrue(self.form("New Person", phone).is_valid())
