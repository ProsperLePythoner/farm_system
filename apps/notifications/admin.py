"""Read-only admin view of notification deliveries, for diagnosing email problems.

Deliveries are system records (they hold what was sent and why it failed), so
nothing here can be added, edited or deleted by hand; old finished ones are
purged automatically by the daily run.
"""

from django.contrib import admin

from .models import NotificationDelivery


@admin.register(NotificationDelivery)
class NotificationDeliveryAdmin(admin.ModelAdmin):
    date_hierarchy = "created_at"
    list_display = (
        "created_at",
        "event_type",
        "recipient_email",
        "status",
        "attempt_count",
        "short_error",
    )
    list_filter = ("status", "event_type")
    ordering = ("-created_at",)
    search_fields = ("recipient_email", "subject", "event_key", "last_error")

    @admin.display(description="Last error")
    def short_error(self, delivery):
        return (delivery.last_error[:80] + "...") if len(delivery.last_error) > 80 else delivery.last_error

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
