"""Tests for audit finding 5: crop maturity bounds and planting edit rules."""

from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.harvests.models import Harvest

from .forms import CropForm, PlantingForm
from .models import Crop, Field, Planting


class CropMaturityTests(TestCase):
    def form(self, days):
        return CropForm({"crop_name": "Test crop", "maturity_days": days, "unit": "kg", "description": ""})

    def test_zero_and_absurd_maturity_are_rejected(self):
        self.assertFalse(self.form(0).is_valid())
        self.assertFalse(self.form(3651).is_valid())

    def test_normal_maturity_is_accepted(self):
        self.assertTrue(self.form(60).is_valid())


class PlantingEditRuleTests(TestCase):
    def setUp(self):
        self.crop = Crop.objects.create(crop_name="Maize", maturity_days=60, unit="kg")
        self.other_crop = Crop.objects.create(crop_name="Beans", maturity_days=45, unit="kg")
        self.field = Field.objects.create(field_name="Block A", field_size=Decimal("2.00"))
        self.planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("100.00"),
            planting_date=date(2026, 1, 1),
        )

    def data(self, **overrides):
        data = {
            "crop": str(self.crop.pk),
            "field": str(self.field.pk),
            "planting_qty_unit": "seeds",
            "quantity_planted": "100.00",
            "planting_date": "2026-01-01",
            "notes": "",
        }
        data.update(overrides)
        return data

    def record_harvest(self):
        Harvest.objects.create(
            planting=self.planting,
            harvesting_date=date(2026, 3, 10),
            quantity_harvested=Decimal("50.00"),
            unit="kg",
        )

    def test_crop_can_change_before_any_harvest(self):
        form = PlantingForm(self.data(crop=str(self.other_crop.pk)), instance=self.planting)
        self.assertTrue(form.is_valid())

    def test_crop_is_locked_once_harvests_exist(self):
        self.record_harvest()
        form = PlantingForm(self.data(crop=str(self.other_crop.pk)), instance=self.planting)

        self.assertTrue(form.fields["crop"].disabled)
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["crop"], self.crop)

    def test_planting_date_cannot_move_after_the_first_harvest(self):
        self.record_harvest()

        late = PlantingForm(self.data(planting_date="2026-03-11"), instance=self.planting)
        same_day = PlantingForm(self.data(planting_date="2026-03-10"), instance=self.planting)

        self.assertFalse(late.is_valid())
        self.assertIn("planting_date", late.errors)
        self.assertTrue(same_day.is_valid())
