"""Tests for findings 9 (reminder catch-up), 11 (retention) and 12 (opt-outs, unique emails)."""

import json
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.forms import ProfileForm, UserUpdateForm
from apps.sales.test_order_edit_guard import SalesEditAndDigestBase

from .models import NotificationDelivery, NotificationOptOut
from .services import (
    _due_reminder_kind,
    eligible_recipients,
    purge_old_deliveries,
    run_scheduled_notifications,
)
from .unsubscribe import make_token

DUE = date(2026, 6, 10)


@override_settings(PAYMENT_DUE_REMINDER_LEAD_DAYS=3, PAYMENT_OVERDUE_REMINDER_INTERVAL_DAYS=7)
class ReminderCatchUpTests(SimpleTestCase):
    def kind(self, days_from_due, sent=()):
        return _due_reminder_kind(DUE, DUE + timedelta(days=days_from_due), set(sent))

    def test_normal_cadence_is_unchanged(self):
        self.assertEqual(self.kind(-3)[0], "before-3-days")
        self.assertEqual(self.kind(0)[0], "due-today")
        self.assertIsNone(self.kind(3, {"due-today"}))
        self.assertEqual(self.kind(7, {"due-today"})[0], "overdue-7-days")
        self.assertIsNone(self.kind(10, {"due-today", "overdue-7-days"}))
        self.assertEqual(self.kind(14, {"due-today", "overdue-7-days"})[0], "overdue-14-days")

    def test_a_skipped_cron_day_is_caught_up(self):
        # Reminder window opens at 3 days before; the run on day -3 was missed.
        key, label = self.kind(-2)
        self.assertEqual(key, "before-3-days")
        self.assertEqual(label, "due in 2 days")
        # Day 7 missed entirely; the next run (day 8) still sends it.
        self.assertEqual(self.kind(8, {"due-today"})[0], "overdue-8-days")

    def test_missed_due_date_still_gets_a_first_overdue_reminder(self):
        self.assertEqual(self.kind(2)[0], "overdue-2-days")


class DeliveryRetentionTests(SalesEditAndDigestBase):
    def delivery(self, status, age_days, event_type="sales_summary", attempts=0):
        record = NotificationDelivery.objects.create(
            event_key=f"k-{status}-{age_days}-{event_type}",
            event_type=event_type,
            recipient=self.admin,
            recipient_identifier=str(self.admin.pk),
            recipient_email=self.admin.email,
            template_name="notifications/emails/audit_digest.txt",
            subject="x",
            status=status,
            attempt_count=attempts,
        )
        NotificationDelivery.objects.filter(pk=record.pk).update(
            created_at=timezone.now() - timedelta(days=age_days)
        )
        return record

    def test_only_old_finished_records_are_deleted(self):
        old_sent = self.delivery(NotificationDelivery.SENT, 120)
        old_pending = self.delivery(NotificationDelivery.PENDING, 120)
        recent_sent = self.delivery(NotificationDelivery.SENT, 5)
        old_digest = self.delivery(NotificationDelivery.SENT, 130, event_type="audit_digest")

        purge_old_deliveries()

        remaining = set(NotificationDelivery.objects.values_list("pk", flat=True))
        self.assertNotIn(old_sent.pk, remaining)
        self.assertIn(old_pending.pk, remaining)
        self.assertIn(recent_sent.pk, remaining)
        # The newest financial digest is kept: it remembers where to resume.
        self.assertIn(old_digest.pk, remaining)

    def test_run_reports_the_purge_count(self):
        self.delivery(NotificationDelivery.SENT, 200)
        self.assertEqual(run_scheduled_notifications()["purged"], 1)


class OptOutTests(SalesEditAndDigestBase):
    def post_toggle(self, category, enabled):
        return self.client.post(
            reverse("notifications:preferences"),
            data=json.dumps({"category": category, "enabled": enabled}),
            content_type="application/json",
        )

    def make_activity(self):
        self.client.post(reverse("sales:order-create"), self.form_data())

    def digests(self):
        return [m for m in mail.outbox if m.subject.startswith("Financial activity summary")]

    def test_preferences_lists_all_categories_available_to_the_admin(self):
        state = self.client.get(reverse("notifications:preferences")).json()

        keys = [c["key"] for c in state["categories"]]
        self.assertEqual(
            keys, ["harvest_window", "payment_reminders", "sales_summary", "financial_activity"]
        )
        self.assertTrue(state["all_enabled"])
        self.assertTrue(all(c["enabled"] for c in state["categories"]))

    def test_preferences_only_include_categories_available_to_the_role(self):
        manager = get_user_model().objects.create_user(
            "farm-manager-notifications",
            email="farm-manager@example.test",
            password="test-password",
        )
        manager.groups.add(Group.objects.get(name="Farm Manager"))
        self.client.force_login(manager)

        state = self.client.get(reverse("notifications:preferences")).json()

        self.assertEqual(
            [category["key"] for category in state["categories"]],
            ["harvest_window"],
        )

    def test_unavailable_category_cannot_be_changed_through_preferences_api(self):
        manager = get_user_model().objects.create_user(
            "farm-manager-notification-api",
            email="farm-manager-api@example.test",
            password="test-password",
        )
        manager.groups.add(Group.objects.get(name="Farm Manager"))
        self.client.force_login(manager)

        for category in ("payment_reminders", "sales_summary", "financial_activity"):
            with self.subTest(category=category):
                response = self.post_toggle(category, False)
                self.assertEqual(response.status_code, 403)
                self.assertFalse(
                    NotificationOptOut.objects.filter(user=manager, category=category).exists()
                )

    def test_toggle_off_and_on(self):
        state = self.post_toggle("financial_activity", False).json()
        self.assertFalse(
            next(c for c in state["categories"] if c["key"] == "financial_activity")["enabled"]
        )
        self.assertTrue(NotificationOptOut.objects.filter(user=self.admin).exists())

        self.post_toggle("financial_activity", True)
        self.assertFalse(NotificationOptOut.objects.filter(user=self.admin).exists())

    def test_bad_requests_are_rejected(self):
        self.assertEqual(self.post_toggle("nonsense", False).status_code, 400)
        self.assertEqual(self.post_toggle([], False).status_code, 400)
        self.assertEqual(
            self.client.post(
                reverse("notifications:preferences"),
                data=json.dumps({"category": "all", "enabled": "yes"}),
                content_type="application/json",
            ).status_code,
            400,
        )

    def test_opted_out_user_gets_no_digest_for_that_category(self):
        self.make_activity()
        self.post_toggle("financial_activity", False)

        run_scheduled_notifications()

        self.assertEqual(self.digests(), [])

    def test_pause_all_stops_every_category(self):
        self.post_toggle("all", False)
        self.assertEqual(list(eligible_recipients((), "sales_summary")), [])
        self.assertEqual(list(eligible_recipients((), "financial_activity")), [])

    def test_opted_in_user_still_gets_the_digest_with_an_unsubscribe_footer(self):
        self.make_activity()

        with override_settings(SITE_URL="https://farm.example.test"):
            run_scheduled_notifications()

        digest = self.digests()[0]
        self.assertIn('You receive "Financial activity" emails', digest.body)
        self.assertIn("https://farm.example.test/notifications/unsubscribe/", digest.body)


class UnsubscribeLinkTests(SalesEditAndDigestBase):
    def setUp(self):
        super().setUp()
        self.client.logout()  # links must work without logging in

    def test_opening_the_link_only_asks_for_confirmation(self):
        token = make_token(self.admin, "sales_summary")

        response = self.client.get(reverse("notifications:unsubscribe", args=[token]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Stop receiving")
        self.assertFalse(NotificationOptOut.objects.exists())

    def test_confirming_unsubscribes(self):
        token = make_token(self.admin, "sales_summary")

        response = self.client.post(reverse("notifications:unsubscribe", args=[token]))

        self.assertContains(response, "no longer receive")
        self.assertTrue(
            NotificationOptOut.objects.filter(user=self.admin, category="sales_summary").exists()
        )

    def test_role_cannot_unsubscribe_from_an_unavailable_category(self):
        manager = get_user_model().objects.create_user(
            "farm-manager-unsubscribe",
            email="farm-manager-unsubscribe@example.test",
            password="test-password",
        )
        manager.groups.add(Group.objects.get(name="Farm Manager"))
        token = make_token(manager, "sales_summary")

        response = self.client.post(reverse("notifications:unsubscribe", args=[token]))

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            NotificationOptOut.objects.filter(
                user=manager,
                category="sales_summary",
            ).exists()
        )

    def test_forged_token_is_rejected(self):
        response = self.client.post(reverse("notifications:unsubscribe", args=["not-a-token"]))

        self.assertEqual(response.status_code, 400)
        self.assertFalse(NotificationOptOut.objects.exists())


class UniqueEmailTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.one = User.objects.create_user("one", email="shared@example.test", password="pw-12345-pw")
        self.two = User.objects.create_user("two", email="other@example.test", password="pw-12345-pw")

    def test_profile_cannot_take_an_address_used_by_another_account_ignoring_case(self):
        form = ProfileForm(
            {"first_name": "", "last_name": "", "email": "  SHARED@Example.test "},
            instance=self.two,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_keeping_your_own_address_is_fine(self):
        form = ProfileForm(
            {"first_name": "", "last_name": "", "email": "SHARED@example.test"},
            instance=self.one,
        )
        self.assertTrue(form.is_valid())

    def test_username_cannot_differ_only_by_case_when_editing(self):
        form = UserUpdateForm(
            {"first_name": "", "last_name": "", "username": "ONE", "email": "", "is_active": "on"},
            instance=self.two,
            request_user=self.one,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("username", form.errors)
