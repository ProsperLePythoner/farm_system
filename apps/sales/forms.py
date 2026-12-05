"""Forms and inline formset validation for orders and their line items."""

from django import forms
from django.contrib.auth import get_user_model
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils import timezone

from apps.harvests.models import Harvest
from apps.customers.models import Customer
from .models import FinancialAuditLog, Order, OrderItem, Payment


REPORTING_PERIOD_CHOICES = (
    ("this_month", "This month"),
    ("previous_month", "Previous month"),
    ("this_quarter", "This quarter"),
    ("this_year", "This year"),
    ("previous_year", "Previous year"),
    ("custom", "Custom dates"),
)


class OrderFilterForm(forms.Form):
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


class SalesReportPeriodForm(forms.Form):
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


class PaymentRegisterFilterForm(forms.Form):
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


class FinancialAuditFilterForm(forms.Form):
    period = forms.ChoiceField(
        choices=SalesReportPeriodForm.PERIOD_CHOICES,
        initial="this_month",
        label="Audit period",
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
        empty_label="All users",
        label="Acting user",
    )
    action = forms.ChoiceField(
        required=False,
        choices=(("", "All actions"),) + FinancialAuditLog.ACTION_CHOICES,
    )
    record_type = forms.ChoiceField(
        required=False,
        choices=(("", "All record types"),) + FinancialAuditLog.RECORD_CHOICES,
        label="Record type",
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


class OrderItemForm(forms.ModelForm):
    """Select a harvest for each new sale line and capture quantity and price."""

    harvest = forms.ModelChoiceField(
        queryset=Harvest.objects.none(),
        required=False,
        help_text="New sale items must be linked to a specific harvest.",
    )

    class Meta:
        model = OrderItem
        fields = ["harvest", "quantity", "unit_price"]
        labels = {
            "unit_price": "Unit price",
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
            "amount_paid": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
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
            f"Maximum amount available for this payment: TSh {available:,.2f}."
        )

    def clean_amount_paid(self):
        amount = self.cleaned_data["amount_paid"]
        balance = self.order.outstanding_balance
        if self.original_amount is not None:
            balance += self.original_amount
        if amount > balance:
            raise forms.ValidationError(
                f"This is more than the outstanding balance of TSh {balance:,.2f}."
            )
        return amount

    def clean_payment_date(self):
        payment_date = self.cleaned_data["payment_date"]
        if payment_date > timezone.localdate():
            raise forms.ValidationError("The payment date cannot be in the future.")
        return payment_date
