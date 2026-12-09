"""The kinds of email the system sends, and who may receive each kind.

This is the single list used by the daily run (to skip people who opted out),
by the preferences dropdown (to draw one toggle per kind) and by the
unsubscribe link in every email.
"""

from dataclasses import dataclass

ORDER_PERMISSIONS = (
    "sales.view_order",
    "sales.view_orderitem",
    "customers.view_customer",
)
PAYMENT_PERMISSIONS = ORDER_PERMISSIONS + ("sales.view_payment",)
HARVEST_PERMISSIONS = (
    "crops.view_planting",
    "crops.view_crop",
    "crops.view_field",
    "harvests.view_harvest",
)

# Pseudo-category meaning "pause every email".
ALL = "all"


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    description: str
    permissions: tuple


CATEGORIES = (
    Category(
        "harvest_window",
        "Harvest windows",
        "Daily alert when plantings are ready or overdue for harvest.",
        HARVEST_PERMISSIONS,
    ),
    Category(
        "payment_reminders",
        "Payment reminders",
        "Orders that are about to fall due, are due today, or are overdue.",
        PAYMENT_PERMISSIONS,
    ),
    Category(
        "sales_summary",
        "Sales summary",
        "A periodic summary of sales, payments and what is still owed.",
        ORDER_PERMISSIONS,
    ),
    Category(
        "financial_activity",
        "Financial activity",
        "A daily summary of orders and payments that were added, changed or removed.",
        ORDER_PERMISSIONS,
    ),
)

CATEGORY_BY_KEY = {category.key: category for category in CATEGORIES}

# Which category each stored delivery type belongs to.
CATEGORY_BY_EVENT_TYPE = {
    "harvest_digest": "harvest_window",
    "payment_due_reminder": "payment_reminders",
    "sales_summary": "sales_summary",
    "audit_digest": "financial_activity",
}
