"""Tests for audit finding 6: stray whitespace in settings, and isolated notification categories."""

import os
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from apps.dashboard.views import DailyDigestCronView
from apps.notifications.services import run_scheduled_notifications
from config import settings as project_settings


class EnvHelperTests(SimpleTestCase):
    def test_env_str_strips_spaces_and_newlines(self):
        with patch.dict(os.environ, {"T_STR": "  secret-value \n"}):
            self.assertEqual(project_settings.env_str("T_STR"), "secret-value")

    def test_env_bool_survives_trailing_newline_and_case(self):
        for raw in ("true\n", " TRUE ", "1", "yes", "on"):
            with self.subTest(raw=raw), patch.dict(os.environ, {"T_BOOL": raw}):
                self.assertTrue(project_settings.env_bool("T_BOOL"))
        for raw in ("false", "0", "no", "", "banana"):
            with self.subTest(raw=raw), patch.dict(os.environ, {"T_BOOL": raw}):
                self.assertFalse(project_settings.env_bool("T_BOOL"))

    def test_env_bool_default_applies_when_unset(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("T_BOOL_UNSET", None)
            self.assertTrue(project_settings.env_bool("T_BOOL_UNSET", True))
            self.assertFalse(project_settings.env_bool("T_BOOL_UNSET", False))

    def test_env_int_blank_uses_default_and_padded_numbers_parse(self):
        with patch.dict(os.environ, {"T_INT": "   "}):
            self.assertEqual(project_settings.env_int("T_INT", 7), 7)
        with patch.dict(os.environ, {"T_INT": " 15\n"}):
            self.assertEqual(project_settings.env_int("T_INT", 7), 15)

    def test_env_int_rejects_garbage_with_a_clear_message(self):
        with patch.dict(os.environ, {"T_INT": "abc"}):
            with self.assertRaisesMessage(ImproperlyConfigured, "T_INT"):
                project_settings.env_int("T_INT", 7)


class IsolatedCategoryTests(TestCase):
    def test_one_failing_category_does_not_stop_the_others(self):
        with patch("apps.notifications.services._queue_harvest_digest", return_value=1), \
             patch("apps.notifications.services._queue_due_date_reminders", side_effect=ValueError("bad interval")), \
             patch("apps.notifications.services._queue_sales_summary", return_value=2), \
             patch("apps.notifications.services._queue_audit_digest", return_value=3):
            with self.assertLogs("apps.notifications.services", level="ERROR"):
                result = run_scheduled_notifications()

        self.assertEqual(result["queued"], 6)
        self.assertEqual(list(result["queue_errors"]), ["payment due reminders"])
        self.assertIn("bad interval", result["queue_errors"]["payment due reminders"])

    def test_clean_run_reports_no_errors(self):
        result = run_scheduled_notifications()
        self.assertEqual(result["queue_errors"], {})


class CronStatusTests(SimpleTestCase):
    def call(self, result):
        request = RequestFactory().get("/cron/", HTTP_AUTHORIZATION="Bearer s3cret")
        with override_settings(CRON_SECRET="s3cret"), patch(
            "apps.dashboard.views.run_scheduled_notifications", return_value=result
        ):
            return DailyDigestCronView.as_view()(request)

    def test_partial_queue_failure_is_reported_as_a_failed_run(self):
        response = self.call(
            {"queued": 1, "attempted": 1, "sent": 1, "failed": 0, "skipped": 0,
             "queue_errors": {"sales summary": "ValueError: x"}}
        )
        self.assertEqual(response.status_code, 502)

    def test_clean_run_is_ok(self):
        response = self.call(
            {"queued": 1, "attempted": 1, "sent": 1, "failed": 0, "skipped": 0, "queue_errors": {}}
        )
        self.assertEqual(response.status_code, 200)
