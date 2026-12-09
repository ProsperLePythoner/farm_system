"""Regression tests for production catalogue and planting CRUD behavior."""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone
from django.urls import reverse

from apps.harvests.models import Harvest
from apps.sales.models import Order, OrderItem
from apps.customers.models import Customer

from .forms import CropForm
from .models import Crop, Field, Planting


class CropAndFieldWorkflowTests(TestCase):
    """Test model-backed pages, reference protection, and workflow links."""

    def setUp(self):
        admin = get_user_model().objects.create_superuser(
            username="workflow-admin",
            email="admin@example.test",
            password="test-password",
        )
        self.client.force_login(admin)
        self.crop = Crop.objects.create(
            crop_name="Tomatoes",
            maturity_days=60,
            unit=Crop.Unit.KILOGRAM,
        )
        self.field = Field.objects.create(
            field_name="North plot",
            field_size=Decimal("1.25"),
        )
        self.planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("40.00"),
            planting_date=date(2026, 10, 1),
        )

    def test_crop_list_and_detail_show_crop_and_plantings(self):
        response = self.client.get(reverse("crops:crop-list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tomatoes")
        self.assertContains(response, reverse("crops:crop-create"))

        detail = self.client.get(reverse("crops:crop-detail", args=[self.crop.pk]))
        self.assertContains(detail, "North plot")
        self.assertContains(
            detail,
            reverse("crops:planting-detail", args=[self.planting.pk]),
        )

    def test_crop_can_be_created_and_updated(self):
        response = self.client.post(
            reverse("crops:crop-create"),
            {
                "crop_name": "Onions",
                "maturity_days": "90",
                "unit": Crop.Unit.BAG,
                "description": "",
            },
        )

        self.assertRedirects(response, reverse("crops:crop-list"))
        onions = Crop.objects.get(crop_name="Onions")
        self.assertEqual(onions.unit, Crop.Unit.BAG)

        response = self.client.post(
            reverse("crops:crop-update", args=[onions.pk]),
            {
                "crop_name": "Red onions",
                "maturity_days": "95",
                "unit": Crop.Unit.BAG,
                "description": "Updated",
            },
        )
        self.assertRedirects(response, reverse("crops:crop-list"))
        onions.refresh_from_db()
        self.assertEqual(onions.crop_name, "Red onions")
        self.assertEqual(onions.maturity_days, 95)

    def test_success_message_is_rendered_after_creating_crop(self):
        response = self.client.post(
            reverse("crops:crop-create"),
            {
                "crop_name": "Peppers",
                "maturity_days": "70",
                "unit": Crop.Unit.KILOGRAM,
                "description": "",
            },
            follow=True,
        )

        self.assertContains(response, "Crop created.")
    def test_crop_form_rejects_unknown_measurement_unit(self):
        form = CropForm(data={
            "crop_name": "Unknown",
            "maturity_days": 50,
            "unit": "some-unit",
            "description": "",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("unit", form.errors)

    def test_crop_delete_is_explained_and_blocked_when_used_by_planting(self):
        response = self.client.get(reverse("crops:crop-delete", args=[self.crop.pk]))
        self.assertContains(response, "cannot be deleted")
        self.assertNotContains(response, "Yes, delete crop")

        response = self.client.post(reverse("crops:crop-delete", args=[self.crop.pk]))
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Crop.objects.filter(pk=self.crop.pk).exists())

    def test_crop_delete_is_blocked_when_used_by_legacy_order_item(self):
        customer = Customer.objects.create(
            customer_name="Market",
            customer_phone="123",
        )
        order = Order.objects.create(customer=customer, order_date=date(2026, 10, 5))
        OrderItem.objects.create(
            order=order,
            crop=self.crop,
            quantity=Decimal("1.00"),
            unit_price=Decimal("10.00"),
            unit="kg",
        )

        response = self.client.post(reverse("crops:crop-delete", args=[self.crop.pk]))

        self.assertEqual(response.status_code, 409)
        self.assertTrue(Crop.objects.filter(pk=self.crop.pk).exists())

    def test_field_list_and_detail_show_plantings(self):
        response = self.client.get(reverse("crops:field-list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "North plot")
        detail = self.client.get(reverse("crops:field-detail", args=[self.field.pk]))
        self.assertContains(detail, "Tomatoes")
        self.assertContains(
            detail,
            reverse("crops:planting-detail", args=[self.planting.pk]),
        )

    def test_field_can_be_created_and_updated(self):
        response = self.client.post(
            reverse("crops:field-create"),
            {
                "field_name": "Greenhouse",
                "field_size": "0.50",
                "notes": "",
            },
        )

        self.assertRedirects(response, reverse("crops:field-list"))
        greenhouse = Field.objects.get(field_name="Greenhouse")

        response = self.client.post(
            reverse("crops:field-update", args=[greenhouse.pk]),
            {
                "field_name": "Greenhouse 1",
                "field_size": "0.75",
                "notes": "Covered",
            },
        )
        self.assertRedirects(response, reverse("crops:field-list"))
        greenhouse.refresh_from_db()
        self.assertEqual(greenhouse.field_name, "Greenhouse 1")
        self.assertEqual(greenhouse.field_size, Decimal("0.75"))

    def test_field_delete_is_blocked_when_it_has_plantings(self):
        response = self.client.post(reverse("crops:field-delete", args=[self.field.pk]))

        self.assertEqual(response.status_code, 409)
        self.assertTrue(Field.objects.filter(pk=self.field.pk).exists())

    def test_unreferenced_crop_and_field_can_be_deleted(self):
        crop = Crop.objects.create(
            crop_name="Corn",
            maturity_days=75,
            unit=Crop.Unit.PIECES,
        )
        field = Field.objects.create(
            field_name="East plot",
            field_size=Decimal("2.00"),
        )

        self.assertRedirects(
            self.client.post(reverse("crops:crop-delete", args=[crop.pk])),
            reverse("crops:crop-list"),
        )
        self.assertRedirects(
            self.client.post(reverse("crops:field-delete", args=[field.pk])),
            reverse("crops:field-list"),
        )
        self.assertFalse(Crop.objects.filter(pk=crop.pk).exists())
        self.assertFalse(Field.objects.filter(pk=field.pk).exists())

    def test_planting_form_links_to_create_missing_catalogue_entries(self):
        self.planting.delete()
        Crop.objects.all().delete()
        Field.objects.all().delete()

        response = self.client.get(reverse("crops:planting-create"))

        self.assertContains(response, reverse("crops:crop-create"))
        self.assertContains(response, reverse("crops:field-create"))
        self.assertContains(response, "Add a crop before creating your first planting.")

    def test_crop_overview_shows_catalogue_counts(self):
        response = self.client.get(reverse("crops:overview"))

        self.assertContains(response, "1 crops")
        self.assertContains(response, "1 fields")
        self.assertContains(response, "1 plantings")

    def test_planting_status_is_derived_from_the_harvest_window(self):
        today = timezone.localdate()
        self.assertEqual(
            self.planting.is_ready_for_harvest,
            today >= self.planting.harvest_start,
        )

        def planting_for_window(start_offset, with_harvest=False):
            planting = Planting.objects.create(
                crop=self.crop,
                field=self.field,
                planting_qty_unit="seeds",
                quantity_planted=Decimal("10.00"),
                planting_date=(
                    today
                    + timedelta(days=start_offset - self.crop.maturity_days)
                ),
            )
            if with_harvest:
                Harvest.objects.create(
                    planting=planting,
                    harvesting_date=today,
                    quantity_harvested=Decimal("2.00"),
                    unit="kg",
                )
            return planting

        self.assertEqual(planting_for_window(8).status, "growing")
        self.assertEqual(planting_for_window(7).status, "growing")
        self.assertEqual(
            planting_for_window(8, with_harvest=True).status,
            "partial",
        )
        self.assertEqual(planting_for_window(-1).status, "ready")
        self.assertEqual(
            planting_for_window(-1, with_harvest=True).status,
            "partial",
        )
        missed = planting_for_window(-5)
        self.assertEqual(missed.status, "ready")
        self.assertEqual(missed.display_status, "missed")
        self.assertEqual(missed.status_label, "Harvest window missed")
        self.assertIn("window has passed", missed.status_description)
        self.assertEqual(
            planting_for_window(-5, with_harvest=True).display_status,
            "partial",
        )
        self.assertEqual(
            planting_for_window(-5, with_harvest=True).status,
            "partial",
        )

    def test_planting_can_be_explicitly_marked_fully_harvested(self):
        Harvest.objects.create(
            planting=self.planting,
            harvesting_date=date(2026, 10, 5),
            quantity_harvested=Decimal("5.00"),
            unit="kg",
        )

        response = self.client.post(
            reverse("crops:planting-update", args=[self.planting.pk]),
            {
                "crop": self.crop.pk,
                "field": self.field.pk,
                "planting_qty_unit": "seeds",
                "quantity_planted": "40.00",
                "planting_date": "2026-10-01",
                "notes": "",
                "harvest_complete": "on",
            },
        )

        self.assertRedirects(
            response,
            reverse("crops:planting-list"),
        )
        self.planting.refresh_from_db()
        self.assertTrue(self.planting.harvest_complete)
        self.assertEqual(self.planting.status, "fully_harvested")
        self.assertTrue(self.planting.is_fully_harvested)
        detail = self.client.get(
            reverse("crops:planting-detail", args=[self.planting.pk])
        )
        self.assertContains(detail, "Fully harvested")
        self.assertNotContains(
            detail,
            reverse("crops:planting-complete", args=[self.planting.pk]),
        )

    def test_planting_detail_prominently_displays_lifecycle_status_and_action(self):
        response = self.client.get(
            reverse("crops:planting-detail", args=[self.planting.pk])
        )

        self.assertContains(response, "Planting lifecycle")
        self.assertContains(response, self.planting.status_label)
        self.assertContains(response, self.planting.status_description)
        self.assertContains(
            response,
            f'class="planting-status planting-status-{self.planting.display_status}"',
        )
        abandon_url = reverse("crops:planting-abandon", args=[self.planting.pk])

        self.assertContains(response, f'action="{abandon_url}"')
        self.assertContains(response, "Mark as failed / abandoned")
        self.assertContains(response, "window.confirm")
        self.assertContains(response, "csrfmiddlewaretoken")
        self.assertNotContains(
            response,
            reverse("crops:planting-complete", args=[self.planting.pk]),
        )

    def test_completion_requires_harvest_and_can_be_explicit_after_harvest(self):
        planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("10.00"),
            planting_date=timezone.localdate() + timedelta(days=10),
        )
        detail_url = reverse("crops:planting-detail", args=[planting.pk])
        complete_url = reverse("crops:planting-complete", args=[planting.pk])
        abandon_url = reverse("crops:planting-abandon", args=[planting.pk])

        # Without a harvest, completion is unavailable.
        detail = self.client.get(detail_url)
        self.assertContains(detail, "Growing")
        self.assertContains(detail, f'action="{abandon_url}"')
        self.assertNotContains(detail, complete_url)

        response = self.client.post(complete_url, follow=True)

        self.assertRedirects(response, detail_url)
        self.assertContains(
            response,
            "Record at least one harvest before marking this planting fully harvested.",
        )
        planting.refresh_from_db()
        self.assertFalse(planting.harvest_complete)
        self.assertFalse(planting.harvests.exists())

        # Once a harvest exists, explicit completion is permitted.
        Harvest.objects.create(
            planting=planting,
            harvesting_date=timezone.localdate(),
            quantity_harvested=Decimal("2.00"),
            unit="kg",
        )

        detail = self.client.get(detail_url)
        self.assertContains(detail, f'action="{complete_url}"')
        self.assertContains(detail, "Mark as fully harvested")
        self.assertContains(detail, "window.confirm")

        response = self.client.post(complete_url, follow=True)

        self.assertRedirects(response, detail_url)
        self.assertContains(response, "Planting marked as fully harvested.")
        self.assertContains(response, "Fully harvested")
        self.assertNotContains(response, complete_url)

        planting.refresh_from_db()
        self.assertTrue(planting.harvest_complete)
        self.assertEqual(planting.status, "fully_harvested")
        self.assertTrue(planting.harvests.exists())

    def test_completed_planting_hides_action_and_rejects_repeated_completion(self):
        self.planting.harvest_complete = True
        self.planting.save(update_fields=["harvest_complete"])
        detail_url = reverse("crops:planting-detail", args=[self.planting.pk])
        complete_url = reverse("crops:planting-complete", args=[self.planting.pk])

        detail = self.client.get(detail_url)
        self.assertContains(detail, "Fully harvested")
        self.assertNotContains(detail, complete_url)
        self.assertEqual(self.client.get(complete_url).status_code, 405)
        response = self.client.post(complete_url, follow=True)
        self.assertRedirects(response, detail_url)
        self.assertContains(response, "already marked fully harvested")
        self.planting.refresh_from_db()
        self.assertTrue(self.planting.harvest_complete)

    def test_user_without_change_permission_cannot_complete_planting(self):
        user = get_user_model().objects.create_user(
            username="planting-viewer",
            password="test-password",
        )
        user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label__in=("crops", "harvests"),
                codename__in=(
                    "view_planting",
                    "view_crop",
                    "view_field",
                    "view_harvest",
                ),
            )
        )
        self.client.force_login(user)
        detail_url = reverse("crops:planting-detail", args=[self.planting.pk])
        complete_url = reverse("crops:planting-complete", args=[self.planting.pk])

        detail = self.client.get(detail_url)
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, complete_url)
        self.assertEqual(self.client.get(complete_url).status_code, 403)
        self.assertEqual(self.client.post(complete_url).status_code, 403)
        self.planting.refresh_from_db()
        self.assertFalse(self.planting.harvest_complete)

    def test_planting_list_uses_consistent_lifecycle_badge(self):
        response = self.client.get(reverse("crops:planting-list"))

        self.assertContains(
            response,
            f'class="planting-status planting-status-{self.planting.display_status}"',
        )
        self.assertContains(response, self.planting.status_label)

    def test_missed_harvest_window_is_red_on_planting_pages_and_timeline(self):
        planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("10.00"),
            planting_date=(
                timezone.localdate()
                - timedelta(days=self.crop.maturity_days + 5)
            ),
        )
        self.assertEqual(planting.status, "ready")
        self.assertEqual(planting.display_status, "missed")

        badge = 'class="planting-status planting-status-missed"'
        self.assertContains(
            self.client.get(reverse("crops:planting-list")),
            badge,
        )
        self.assertContains(
            self.client.get(
                reverse("crops:planting-detail", args=[planting.pk])
            ),
            badge,
        )
        timeline = self.client.get(reverse("crops:field-board"))
        self.assertContains(timeline, "fb-status-missed")
        self.assertContains(timeline, "fb-marker-missed")
        self.assertContains(timeline, "Harvest window missed")

    def test_editing_harvest_records_does_not_auto_complete_planting(self):
        planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("10.00"),
            planting_date=timezone.localdate(),
        )
        harvest = Harvest.objects.create(
            planting=planting,
            harvesting_date=timezone.localdate(),
            quantity_harvested=Decimal("2.00"),
            unit="kg",
        )

        response = self.client.post(
            reverse("harvests:harvest-update", args=[harvest.pk]),
            {
                "harvesting_date": timezone.localdate().isoformat(),
                "quantity_harvested": "3.00",
                "notes": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("crops:planting-detail", args=[planting.pk]),
        )
        planting.refresh_from_db()
        self.assertFalse(planting.harvest_complete)
        self.assertEqual(planting.status, "partial")

    def test_deleting_the_last_harvest_changes_partial_back_to_ready_or_growing(self):
        self.crop.maturity_days = 1
        self.crop.save(update_fields=["maturity_days"])
        planting = Planting.objects.create(
            crop=self.crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("10.00"),
            planting_date=timezone.localdate() - timedelta(days=2),
        )
        harvest = Harvest.objects.create(
            planting=planting,
            harvesting_date=timezone.localdate(),
            quantity_harvested=Decimal("2.00"),
            unit="kg",
        )

        self.assertEqual(planting.status, "partial")
        response = self.client.post(
            reverse("harvests:harvest-delete", args=[harvest.pk])
        )
        self.assertRedirects(
            response,
            reverse("crops:planting-detail", args=[planting.pk]),
        )
        planting.refresh_from_db()
        self.assertEqual(planting.status, "ready")

    def test_field_board_renders_planting_summary_and_harvest_action(self):
        response = self.client.get(reverse("crops:field-board"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Crop Timeline")
        self.assertContains(response, "Fields in production")
        self.assertContains(response, "Plantings by field")
        self.assertContains(response, "Plantings by crop")
        self.assertContains(response, "Harvest activity")
        self.assertContains(response, "Tomatoes")
        self.assertContains(response, "North plot")
        self.assertContains(
            response,
            reverse("harvests:harvest-create", args=[self.planting.pk]),
        )
        self.assertEqual(response.context["field_count"], 1)
        self.assertEqual(response.context["planting_count"], 1)

    def test_field_board_filters_by_crop_and_search(self):
        other_crop = Crop.objects.create(
            crop_name="Green beans",
            maturity_days=50,
            unit=Crop.Unit.KILOGRAM,
        )
        Planting.objects.create(
            crop=other_crop,
            field=self.field,
            planting_qty_unit="seeds",
            quantity_planted=Decimal("15.00"),
            planting_date=date(2026, 10, 5),
        )

        response = self.client.get(
            reverse("crops:field-board"),
            {"crop": other_crop.pk, "q": "North"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Green beans")
        displayed_crops = {
            item["planting"].crop.crop_name
            for row in response.context["field_rows"]
            for item in row["plantings"]
        }
        self.assertEqual(displayed_crops, {"Green beans"})
        self.assertEqual(response.context["planting_count"], 1)

    def test_field_board_rejects_invalid_filters(self):
        response = self.client.get(
            reverse("crops:field-board"),
            {"weeks": "999"},
        )

        self.assertEqual(response.status_code, 400)

    def test_field_board_requires_an_application_role_and_permissions(self):
        url = reverse("crops:field-board")
        self.assertEqual(self.client.get(url).status_code, 200)

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_user_without_change_permission_cannot_mark_planting_complete(self):
        user = get_user_model().objects.create_user(
            username="view-only-user",
            password="test-password",
        )
        self.client.force_login(user)

        response = self.client.post(
            reverse("crops:planting-update", args=[self.planting.pk]),
            {
                "crop": self.crop.pk,
                "field": self.field.pk,
                "planting_qty_unit": "seeds",
                "quantity_planted": "40.00",
                "planting_date": "2026-10-01",
                "notes": "",
                "harvest_complete": "on",
            },
        )

        self.assertEqual(response.status_code, 403)
        self.planting.refresh_from_db()
        self.assertFalse(self.planting.harvest_complete)

    def test_delete_planting_with_harvest_renders_blocked_state(self):
        Harvest.objects.create(
            planting=self.planting,
            harvesting_date=date(2026, 12, 1),
            quantity_harvested=Decimal("5.00"),
            unit="kg",
        )

        response = self.client.post(
            reverse("crops:planting-delete", args=[self.planting.pk])
        )

        self.assertEqual(response.status_code, 409)
        self.assertTrue(Planting.objects.filter(pk=self.planting.pk).exists())
