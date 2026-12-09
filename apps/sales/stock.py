"""Sales-versus-stock rules: a harvest can never be sold beyond what was harvested.

Two layers use these helpers:

* the order form, for friendly per-row messages while the user types, and
* the order save, which locks the harvest rows and checks again, because two
  people can submit at the same moment and only a lock makes that safe.
"""

from collections import defaultdict
from decimal import Decimal

from apps.harvests.models import Harvest


def format_quantity(value, unit=""):
    text = f"{value:,.2f}".rstrip("0").rstrip(".")
    return f"{text} {unit}".strip()


class StockShortfall(Exception):
    """Raised inside the save transaction to roll it back."""

    def __init__(self, problems):
        super().__init__("Not enough harvest stock.")
        self.problems = problems


def lock_harvests(harvest_ids):
    """Lock these harvest rows (always in id order, so two saves cannot deadlock)."""
    if harvest_ids:
        list(Harvest.objects.select_for_update().filter(pk__in=harvest_ids).order_by("pk"))


def stock_problems(requested, exclude_order_id=None):
    """Return a message for every harvest asked for more than is left.

    ``requested`` maps harvest id -> total quantity this order wants from it.
    Everything sold on *other* orders is subtracted first.
    """
    problems = {}
    harvests = Harvest.objects.select_related("planting__crop").filter(pk__in=requested)
    for harvest in harvests:
        available = harvest.quantity_harvested - harvest.sold_quantity_excluding(exclude_order_id)
        wanted = requested[harvest.pk]
        if wanted > available:
            left = max(available, Decimal("0"))
            problems[harvest.pk] = (
                f"Only {format_quantity(left, harvest.unit)} of this harvest "
                f"({harvest.planting.crop.crop_name}, {harvest.harvesting_date:%d %b %Y}) "
                f"is left to sell, but {format_quantity(wanted, harvest.unit)} was requested."
            )
    return problems


def requested_from_items(items):
    """Sum quantities per harvest for saved order items."""
    requested = defaultdict(Decimal)
    for item in items:
        if item.harvest_id:
            requested[item.harvest_id] += item.quantity
    return requested
