"""Sales models for customer orders, line items, and payment installments."""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import DecimalField, ExpressionWrapper, F, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce, Round
from django.utils import timezone

from .money import MIN_AMOUNT, MIN_AMOUNT_MESSAGE, round_tsh

class OrderQuerySet(models.QuerySet):
    """Order queries that can compute money totals inside the database."""

    def with_totals(self, as_of=None):
        """Annotate ``annotated_total``, ``annotated_paid`` and ``annotated_balance``.

        The totals are summed by the database in one query, instead of loading
        every item and payment row of every order into Python. Two correlated
        sub-queries are used on purpose: joining items and payments in a single
        query would repeat each payment once per item and inflate the sums.
        When ``as_of`` is supplied, only payments recorded on or before that
        date contribute to the annotated paid total.

        ``Order.total_amount``, ``total_paid`` and ``outstanding_balance``
        transparently use these values when present, so templates do not change.
        """
        items = (
            OrderItem.objects.filter(order=OuterRef("pk"))
            .order_by()
            .values("order")
            .annotate(
                total=Sum(
                    line_total_expression()
                )
            )
            .values("total")
        )
        payment_rows = Payment.objects.filter(order=OuterRef("pk"))
        if as_of is not None:
            payment_rows = payment_rows.filter(payment_date__lte=as_of)
        payments = (
            payment_rows
            .order_by()
            .values("order")
            .annotate(total=Sum("amount_paid"))
            .values("total")
        )
        zero = Value(0, output_field=MONEY)
        return self.annotate(
            annotated_total=Coalesce(Subquery(items, output_field=MONEY), zero),
            annotated_paid=Coalesce(Subquery(payments, output_field=MONEY), zero),
        ).annotate(annotated_balance=F("annotated_total") - F("annotated_paid"))

    def with_outstanding_balance(self):
        """Orders whose recorded payments do not yet cover their total."""
        return self.with_totals().filter(annotated_balance__gt=0)

    def with_outstanding_balance_as_of(self, as_of):
        """Orders with a positive balance using payments recorded by ``as_of``."""
        return self.with_totals(as_of=as_of).filter(annotated_balance__gt=0)

MONEY = DecimalField(max_digits=16, decimal_places=2)


def line_total_expression():
    """Database line total: quantity x unit price, rounded to a whole shilling.

    The one definition used by order totals, reports and the dashboard, so they
    always agree with ``OrderItem.line_total``.
    """
    return Round(
        ExpressionWrapper(F("quantity") * F("unit_price"), output_field=MONEY),
        0,
    )


class Order(models.Model):
    """
    Customer purchase.

    Totals are derived from related order items and payments.
    """

    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.PROTECT,
        related_name="orders"
    )

    order_date = models.DateField()

    payment_due_date = models.DateField(
        blank=True,
        null=True,
    )

    notes = models.TextField(
        blank=True
    )

    # ------------------------------
    # TIMESTAMP FIELDS!

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    # ------------------------------

    objects = OrderQuerySet.as_manager()

    @property
    def total_amount(self):
        """
        Sum of all order items.

        Not stored.
        Calculated. 🐱‍👤 (Cat-stealthy smart)

        Each order item's quantity multiplied by its unit price contributes.
        When the order came from ``Order.objects.with_totals()`` the database
        has already summed it, so no extra rows are read.
        """

        if hasattr(self, "annotated_total"):
            return self.annotated_total

        total = Decimal("0.00")

        for item in self.items.all():
            total += item.line_total

        return total # i.e., derived value

    @property
    def total_paid(self):
        """Sum of recorded payment installments."""
        if hasattr(self, "annotated_paid"):
            return self.annotated_paid
        return sum(
            (payment.amount_paid for payment in self.payments.all()),
            Decimal("0.00"),
        )

    @property
    def outstanding_balance(self):
        '''
        Determine the order's outstanding balance (payment due)

        The value is calculated as the order total minus recorded payments.
        '''

        if hasattr(self, "annotated_balance"):
            return self.annotated_balance
        return self.total_amount - self.total_paid
    
    @property
    def status(self):
        '''
        Determine the status of the order's payment

        (probably useful for some arbitrary dashboard)
        '''

        total_paid = self.total_paid
        if total_paid == 0:
            return "pending"

        if total_paid < self.total_amount:
            return "partial"

        return "paid"

    @property
    def payment_due_status(self):
        """Derive the due-state label from the due date and outstanding balance."""
        if self.status == "paid":
            return "paid"
        if not self.payment_due_date:
            return "no_due_date"

        today = timezone.localdate()
        if self.payment_due_date < today:
            return "overdue"
        if self.payment_due_date == today:
            return "due_today"
        return "not_yet_due"

    @property
    def payment_due_status_label(self):
        labels = {
            "paid": "Fully paid",
            "no_due_date": "No due date",
            "overdue": "Overdue",
            "due_today": "Due today",
            "not_yet_due": "Not yet due",
        }
        return labels[self.payment_due_status]

    # ------------------------------

    '''
    Not urgent, but eventually add model validation:
    
    def clean(self):
    if self.amount_paid > self.order.outstanding_balance:
        raise ValidationError(...)
    '''

    def __str__(self):
        return f"{self.customer.customer_name} [{self.order_date}]"


class OrderItem(models.Model):
    """
    Single line item
    inside an order.

    A new item can link the sold quantity to a specific harvest.
    """

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items"
    )

    crop = models.ForeignKey(
        "crops.Crop",
        on_delete=models.PROTECT,
        related_name="order_items",
    )

    harvest = models.ForeignKey(
        "harvests.Harvest",
        on_delete=models.PROTECT,
        related_name="order_items",
        null=True,
        blank=True,
        help_text="Blank only for sales entered before harvest tracking.",
    )

    unit = models.CharField(max_length=20)

    quantity = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(MIN_AMOUNT, message=MIN_AMOUNT_MESSAGE)],
    )

    @property
    def line_total(self):
        """Quantity multiplied by unit price, rounded to a whole shilling."""
        return round_tsh(self.quantity * self.unit_price)

    def clean(self):
        """Require a selected harvest to belong to the selected crop."""
        super().clean()
        if self.harvest_id and self.crop_id:
            harvest_crop_id = self.harvest.planting.crop_id
            if self.crop_id != harvest_crop_id:
                raise ValidationError({
                    "harvest": "The selected harvest must be for the selected crop."
                })

    def save(self, *args, **kwargs):
        """Copy crop and unit from a linked harvest for historical consistency."""
        if self.harvest_id:
            self.crop = self.harvest.planting.crop
            self.unit = self.harvest.unit
        elif not self.unit and self.crop_id:
            self.unit = self.crop.unit
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.crop.crop_name} - {self.quantity}"


class Payment(models.Model):
    """
    Payment installment.

    Multiple installments may contribute to an order's total paid.
    """

    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name="payments",
    )

    amount_paid = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))]
    )

    @property
    def payment_due(self):
        """Placeholder; outstanding balance is currently calculated on Order."""
        pass # implement this to calculate outstanding balance dynamically

    payment_date = models.DateField()

    # ------------------------------
    # TIMESTAMP FIELDS!

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    # ------------------------------


    def __str__(self):
        return (
            f"Payment received: Tsh.{self.amount_paid}, for {self.order}"
        )


class FinancialAuditLog(models.Model):
    ACTION_CREATED = "created"
    ACTION_UPDATED = "updated"
    ACTION_DELETED = "deleted"
    ACTION_CHOICES = (
        (ACTION_CREATED, "Created"),
        (ACTION_UPDATED, "Updated"),
        (ACTION_DELETED, "Deleted"),
    )
    RECORD_ORDER = "order"
    RECORD_PAYMENT = "payment"
    RECORD_CHOICES = (
        (RECORD_ORDER, "Sales order"),
        (RECORD_PAYMENT, "Payment"),
    )

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sales_financial_audit_entries",
    )
    actor_username = models.CharField(max_length=150)
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    record_type = models.CharField(max_length=10, choices=RECORD_CHOICES)
    record_identifier = models.CharField(max_length=64)
    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sales_financial_audit_entries",
    )
    customer_identifier = models.CharField(max_length=64, blank=True)
    order = models.ForeignKey(
        Order,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="financial_audit_entries",
    )
    order_identifier = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    previous_values = models.JSONField(null=True, blank=True)
    new_values = models.JSONField(null=True, blank=True)
    description = models.CharField(max_length=255)

    class Meta:
        default_permissions = ()
        permissions = (
            ("view_sales_audit", "Can view sales financial audit history"),
        )
        ordering = ("-created_at", "-pk")
        indexes = (
            models.Index(fields=("created_at", "action")),
            models.Index(fields=("record_type", "record_identifier")),
            models.Index(fields=("order_identifier",)),
            models.Index(fields=("customer_identifier",)),
        )

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Financial audit records cannot be modified.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Financial audit records cannot be deleted.")

    def __str__(self):
        return f"{self.get_action_display()} {self.get_record_type_display()} #{self.record_identifier}"