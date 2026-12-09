"""Form for creating and editing customer contact details."""

import re

from django import forms

from .models import Customer

_PHONE_CHARACTERS = re.compile(r"^[0-9+\-\s().]+$")


def canonical_phone(value):
    """Digits only, with Tanzanian local numbers written in international form.

    "0712 345 678" and "+255 712 345 678" are the same phone, so they must
    compare equal when looking for duplicate customers.
    """
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("0") and len(digits) == 10:
        digits = "255" + digits[1:]
    return digits


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = [
            "customer_name",
            "customer_phone",
            "customer_location",
            "notes",
        ]
        labels = {
            "customer_name": "Name",
            "customer_phone": "Phone",
            "customer_location": "Location",
            "notes": "Notes",
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def clean_customer_name(self):
        return " ".join(self.cleaned_data["customer_name"].split())

    def clean_customer_phone(self):
        phone = " ".join(self.cleaned_data["customer_phone"].split())
        if not _PHONE_CHARACTERS.match(phone):
            raise forms.ValidationError(
                "Use only digits, spaces and + - ( ) . in the phone number."
            )
        if not 7 <= len(re.sub(r"\D", "", phone)) <= 15:
            raise forms.ValidationError("Enter a phone number with 7 to 15 digits.")
        return phone

    def clean(self):
        cleaned_data = super().clean()
        name = cleaned_data.get("customer_name")
        phone = cleaned_data.get("customer_phone")
        if name and phone:
            same_name = Customer.objects.filter(customer_name__iexact=name)
            if self.instance.pk:
                same_name = same_name.exclude(pk=self.instance.pk)
            wanted = canonical_phone(phone)
            if any(canonical_phone(other.customer_phone) == wanted for other in same_name):
                self.add_error(
                    None,
                    "A customer with this name and phone number already exists.",
                )
        return cleaned_data
