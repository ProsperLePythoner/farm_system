"""Run, or preview, scheduled farm notifications.

Examples
    python manage.py send_reminders --dry-run
    python manage.py send_reminders --date 2026-11-02
    python manage.py send_reminders

Vercel Cron invokes the same centralized notification service once per day.
"""

from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.notifications.services import (
    preview_scheduled_notifications,
    run_scheduled_notifications,
)


class Command(BaseCommand):
    help = "Run scheduled notifications, or print a no-send preview."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Print the emails instead of sending them.")
        parser.add_argument("--date", help="Pretend today is this date (YYYY-MM-DD).")

    def handle(self, *args, **options):
        today = None
        if options["date"]:
            try:
                today = date.fromisoformat(options["date"])
            except ValueError as exc:
                raise CommandError("--date must look like 2026-11-02") from exc

        if options["dry_run"]:
            digests = preview_scheduled_notifications(today)
            if not digests:
                self.stdout.write("No one has anything to act on; no emails would be sent.")
            for user, subject, text in digests:
                self.stdout.write(
                    f"\n=== To: {user.get_username()} <{user.email}>\n=== Subject: {subject}\n\n{text}"
                )
            self.stdout.write(self.style.SUCCESS(f"\n{len(digests)} email(s) would be sent."))
            return

        result = run_scheduled_notifications(today)
        style = self.style.SUCCESS if not result["failed"] else self.style.ERROR
        self.stdout.write(
            style(
                f"Queued: {result['queued']}, attempted: {result['attempted']}, "
                f"sent: {result['sent']}, failed: {result['failed']}, "
                f"skipped: {result['skipped']}"
            )
        )