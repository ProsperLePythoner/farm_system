"""Forms and inline formset validation for orders and their line items."""

from collections import defaultdict
from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils import timezone

from apps.harvests.models import Harvest
from apps.customers.models import Customer
from .models import FinancialAuditLog, Order, OrderItem, Payment
from .money import MIN_AMOUNT, is_whole_shilling, round_tsh
from .stock import format_quantity, stock_problems


REPORTING_PERIOD_CHOICES = (
    ("this_month", "This month"),
    ("previous_month", "Previous month"),
    ("this_quarter", "This quarter"),
    ("this_year", "This year"),
    ("previous_year", "Previous year"),
    ("custom", "Custom dates"),
)


# Longest custom reporting period accepted (about five years). Pages that list
# one row per month would otherwise try to render thousands of rows for a typo
# such as a start date in year 0001.
MAX_CUSTOM_PERIOD_DAYS = 5 * 366


class PeriodLengthMixin:
    """Reject custom periods longer than MAX_CUSTOM_PERIOD_DAYS.

    List this mixin before ``forms.Form``. It runs after the form's own checks
    (required dates, start before end) and only looks at valid custom periods.
    """

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("period") == "custom":
            start, end = cleaned_data.get("start_date"), cleaned_data.get("end_date")
            if start and end and (end - start).days > MAX_CUSTOM_PERIOD_DAYS:
                self.add_error(
                    "end_date",
                    "Choose a period of five years or less.",
                )
        return cleaned_data


class OrderFilterForm(PeriodLengthMixin, forms.Form):
    """Validated query parameters for the sales order list."""

    period = forms.ChoiceField(
        choices=REPORTING_PERIOD_CHOICES,
        initial="this_month",
        label="Order date period",
    )
    start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="From",
    )
    end_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="To",
    )
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.order_by("customer_name", "pk"),
        required=False,
        empty_label="All customers",
    )
    payment = forms.ChoiceField(
        required=False,
        choices=(
            ("", "All orders"),
            ("unpaid", "Unpaid or partially paid"),
            ("partial", "Partially paid"),
            ("paid", "Fully paid"),
        ),
    )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("period") == "custom":
            start_date = cleaned_data.get("start_date")
            end_date = cleaned_data.get("end_date")
            if not start_date:
                self.add_error("start_date", "Enter a start date for the custom period.")
            if not end_date:
                self.add_error("end_date", "Enter an end date for the custom period.")
            if start_date and end_date and start_date > end_date:
                raise forms.ValidationError("Start date cannot be later than end date.")
        return cleaned_data


class SalesReportPeriodForm(PeriodLengthMixin, forms.Form):
    PERIOD_CHOICES = REPORTING_PERIOD_CHOICES

    period = forms.ChoiceField(
        choices=PERIOD_CHOICES,
        initial="this_month",
        label="Reporting period",
    )
    start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="From",
    )
    end_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="To",
    )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("period") == "custom":
            start_date = cleaned_data.get("start_date")
            end_date = cleaned_data.get("end_date")
            if not start_date:
                self.add_error("start_date", "Enter a start date for the custom period.")
            if not end_date:
                self.add_error("end_date", "Enter an end date for the custom period.")
            if start_date and end_date and start_date > end_date:
                raise forms.ValidationError("Start date cannot be later than end date.")
        return cleaned_data


class PaymentRegisterFilterForm(PeriodLengthMixin, forms.Form):
    period = forms.ChoiceField(
        choices=SalesReportPeriodForm.PERIOD_CHOICES,
        initial="this_month",
        label="Payment period",
    )
    start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="From payment date",
    )
    end_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="To payment date",
    )
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.order_by("customer_name", "pk"),
        required=False,
        empty_label="All customers",
    )
    order = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=2147483647,
        label="Order number",
        widget=forms.NumberInput(attrs={"min": "1", "max": "2147483647", "step": "1"}),
    )
    search = forms.CharField(
        required=False,
        max_length=100,
        label="Search",
        help_text="Customer name or order number.",
    )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("period") == "custom":
            start_date = cleaned_data.get("start_date")
            end_date = cleaned_data.get("end_date")
            if not start_date:
                self.add_error("start_date", "Enter a start date for the custom period.")
            if not end_date:
                self.add_error("end_date", "Enter an end date for the custom period.")
            if start_date and end_date and start_date > end_date:
                raise forms.ValidationError("Start date cannot be later than end date.")
        return cleaned_data


class FinancialAuditFilterForm(PeriodLengthMixin, forms.Form):
    period = forms.ChoiceField(
        choices=SalesReportPeriodForm.PERIOD_CHOICES,
        initial="this_month",
        label="When",
    )
    start_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="From",
    )
    end_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label="To",
    )
    actor = forms.ModelChoiceField(
        queryset=get_user_model().objects.order_by("username", "pk"),
        required=False,
        empty_label="Everyone",
        label="Who",
    )
    action = forms.ChoiceField(
        required=False,
        choices=(
            ("", "Anything"),
            (FinancialAuditLog.ACTION_CREATED, "Added"),
            (FinancialAuditLog.ACTION_UPDATED, "Changed"),
            (FinancialAuditLog.ACTION_DELETED, "Removed"),
        ),
        label="What happened",
    )
    record_type = forms.ChoiceField(
        required=False,
        choices=(
            ("", "Orders and payments"),
            (FinancialAuditLog.RECORD_ORDER, "Orders"),
            (FinancialAuditLog.RECORD_PAYMENT, "Payments"),
        ),
        label="Showing",
    )
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.order_by("customer_name", "pk"),
        required=False,
        empty_label="All customers",
    )
    order_identifier = forms.IntegerField(
        required=False,
        min_value=1,
        label="Order number",
    )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("period") == "custom":
            start_date = cleaned_data.get("start_date")
            end_date = cleaned_data.get("end_date")
            if not start_date:
                self.add_error("start_date", "Enter a start date for the custom period.")
            if not end_date:
                self.add_error("end_date", "Enter an end date for the custom period.")
            if start_date and end_date and start_date > end_date:
                raise forms.ValidationError("Start date cannot be later than end date.")
        return cleaned_data


class OrderForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ["customer", "order_date", "payment_due_date", "notes"]
        labels = {
            "payment_due_date": "Payment due date",
        }
        widgets = {
            "order_date": forms.DateInput(attrs={"type": "date"}),
            "payment_due_date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }


class HarvestChoiceField(forms.ModelChoiceField):
    """Harvest dropdown that shows how much of each harvest is still unsold."""

    def label_from_instance(self, harvest):
        remaining = harvest.remaining_quantity
        left = (
            "sold out"
            if remaining <= 0
            else f"{format_quantity(remaining, harvest.unit)} left"
        )
        return (
            f"{harvest.planting.crop.crop_name} \u00b7 {harvest.planting.field.field_name} "
            f"\u00b7 {harvest.harvesting_date:%d %b %Y} \u00b7 {left}"
        )


class OrderItemForm(forms.ModelForm):
    """Select a harvest for each new sale line and capture quantity and price."""

    harvest = HarvestChoiceField(
        queryset=Harvest.objects.none(),
        required=False,
        help_text="New sale items must be linked to a specific harvest.",
    )

    class Meta:
        model = OrderItem
        fields = ["harvest", "quantity", "unit_price"]
        labels = {
            "unit_price": "Unit price (TSh)",
        }
        widgets = {
            "unit_price": forms.NumberInput(attrs={"step": "0.01", "min": "50", "inputmode": "decimal"}),
        }
        help_texts = {
            "unit_price": (
                "Price for one unit of the selected harvest produce. "
                "Quantity multiplied by unit price gives the line total."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["harvest"].queryset = (
            Harvest.objects
            .with_stock()
            .select_related("planting__crop", "planting__field")
            .order_by("-harvesting_date", "-pk")
        )

    def clean(self):
        cleaned_data = super().clean()
        harvest = cleaned_data.get("harvest")
        quantity = cleaned_data.get("quantity")
        unit_price = cleaned_data.get("unit_price")

        if not self.instance.pk and (quantity or unit_price) and not harvest:
            self.add_error("harvest", "Select a harvest for this sale item.")

        return cleaned_data

    def save(self, commit=True):
        item = super().save(commit=False)
        if item.harvest_id:
            item.crop = item.harvest.planting.crop
            item.unit = item.harvest.unit
        if commit:
            item.save()
            self.save_m2m()
        return item


class BaseOrderItemFormSet(BaseInlineFormSet):
    """Require an order to keep at least one non-deleted item."""

    def add_fields(self, form, index):
        """Explain that selecting DELETE removes this row when the order is saved."""
        super().add_fields(form, index)
        if "DELETE" in form.fields:
            form.fields["DELETE"].label = "Remove this item"
            form.fields["DELETE"].help_text = "Removed when you save the order."

    def clean(self):
        super().clean()
        if any(self.errors):
            return

        remaining_items = 0
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            if form.instance.pk or form.cleaned_data.get("harvest"):
                remaining_items += 1

        if remaining_items == 0:
            raise forms.ValidationError("An order must contain at least one item.")

        order_total = 0
        for form in self.forms:
            data = form.cleaned_data
            if not data or data.get("DELETE"):
                continue
            quantity, unit_price = data.get("quantity"), data.get("unit_price")
            if quantity is not None and unit_price is not None:
                order_total += round_tsh(quantity * unit_price)
        if order_total < MIN_AMOUNT:
            raise forms.ValidationError(
                "The order total must be at least TSh 50, the smallest payable amount."
            )

        # Never sell more of a harvest than was harvested (this order's own
        # current lines are not counted twice). The save re-checks this under a
        # lock; this pass just gives a clear message on the offending row.
        requested = defaultdict(Decimal)
        rows = defaultdict(list)
        for form in self.forms:
            data = form.cleaned_data
            if not data or data.get("DELETE"):
                continue
            harvest, quantity = data.get("harvest"), data.get("quantity")
            if harvest and quantity is not None:
                requested[harvest.pk] += quantity
                rows[harvest.pk].append(form)
        for harvest_id, message in stock_problems(
            requested, exclude_order_id=self.instance.pk
        ).items():
            for form in rows[harvest_id]:
                form.add_error("quantity", message)


OrderItemFormSet = inlineformset_factory(
    Order,
    OrderItem,
    form=OrderItemForm,
    formset=BaseOrderItemFormSet,
    fields=["harvest", "quantity", "unit_price"],
    extra=1,
    can_delete=True,
)


class PaymentForm(forms.ModelForm):
    """Record one payment installment against a single order.

    The order comes from the URL, not from the form, so a payment cannot be
    attached to a different order by editing the submitted data. A payment may
    not exceed what the customer still owes, which keeps the outstanding
    balance from silently going negative.
    """

    class Meta:
        model = Payment
        fields = ["amount_paid", "payment_date"]
        labels = {
            "amount_paid": "Amount received (TSh)",
            "payment_date": "Date received",
        }
        widgets = {
            "payment_date": forms.DateInput(attrs={"type": "date"}),
            "amount_paid": forms.NumberInput(attrs={"step": "1", "min": "1", "inputmode": "numeric"}),
        }

    def __init__(self, *args, order, **kwargs):
        super().__init__(*args, **kwargs)
        self.order = order
        self.original_amount = kwargs.get("instance").amount_paid if kwargs.get("instance") and kwargs["instance"].pk else None
        self.fields["payment_date"].initial = timezone.localdate()
        available = order.outstanding_balance
        if self.original_amount is not None:
            available += self.original_amount
        self.fields["amount_paid"].help_text = (
            f"Whole shillings, at least TSh 50 (unless it clears the remaining balance). "
            f"Maximum for this payment: TSh {available:,.0f}."
        )

    def clean_amount_paid(self):
        amount = self.cleaned_data["amount_paid"]
        balance = self.order.outstanding_balance
        if self.original_amount is not None:
            balance += self.original_amount
        if not is_whole_shilling(amount):
            raise forms.ValidationError("Enter a whole number of shillings.")
        if amount > balance:
            raise forms.ValidationError(
                f"This is more than the outstanding balance of TSh {balance:,.0f}."
            )
        if amount < MIN_AMOUNT and amount != balance:
            raise forms.ValidationError(
                "The minimum payment is TSh 50, unless it settles the remaining balance."
            )
        return amount

    def clean_payment_date(self):
        payment_date = self.cleaned_data["payment_date"]
        if payment_date > timezone.localdate():
            raise forms.ValidationError("The payment date cannot be in the future.")
        return payment_date
