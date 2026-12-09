"""Harvest event model and validation for a planting's recorded output."""

from django.db import models
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db.models import DecimalField, ExpressionWrapper, F, Sum, Value
from django.db.models.functions import Coalesce

QUANTITY = DecimalField(max_digits=14, decimal_places=2)


class HarvestQuerySet(models.QuerySet):
    def with_stock(self):
        """Annotate how much of each harvest is sold and how much is left.

        ``annotated_sold`` sums the quantity of every order item linked to the
        harvest; ``annotated_remaining`` is what can still be sold.
        """
        return self.annotate(
            annotated_sold=Coalesce(
                Sum("order_items__quantity"),
                Value(Decimal("0.00"), output_field=QUANTITY),
                output_field=QUANTITY,
            ),
        ).annotate(
            annotated_remaining=ExpressionWrapper(
                F("quantity_harvested") - F("annotated_sold"),
                output_field=QUANTITY,
            ),
        )


class Harvest(models.Model):
    """
    A single harvest event.

    One planting can produce
    many harvest records.

    Each record retains the unit used when that harvest was recorded.
    """

    planting = models.ForeignKey(
        "crops.Planting",
        on_delete=models.PROTECT,
        related_name="harvests",
    )

    harvesting_date = models.DateField()

    unit = models.CharField(max_length=20)

    quantity_harvested = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    notes = models.TextField(blank=True)

    objects = HarvestQuerySet.as_manager()

    class Meta:
        ordering = ["-harvesting_date", "-pk"]

    def sold_quantity_excluding(self, order_id=None):
        """Quantity sold from this harvest, optionally ignoring one order.

        Ignoring the order being edited stops its own current lines from being
        counted twice against the stock.
        """
        items = self.order_items.all()
        if order_id is not None:
            items = items.exclude(order_id=order_id)
        return items.aggregate(total=Sum("quantity"))["total"] or Decimal("0.00")

    @property
    def sold_quantity(self):
        if hasattr(self, "annotated_sold"):
            return self.annotated_sold
        return self.sold_quantity_excluding()

    @property
    def remaining_quantity(self):
        if hasattr(self, "annotated_remaining"):
            return self.annotated_remaining
        return self.quantity_harvested - self.sold_quantity

    def clean(self):
        """Reject a harvest date that precedes its associated planting."""
        super().clean()
        if (
            self.planting_id
            and self.harvesting_date
            and self.harvesting_date < self.planting.planting_date
        ):
            raise ValidationError({
                "harvesting_date": "Harvest date cannot be before the planting date."
            })

    def __str__(self):
        return (
            f"{self.planting.crop.crop_name} "
            f"({self.quantity_harvested} {self.unit}) on {self.harvesting_date}"
        )
