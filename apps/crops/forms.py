"""Model forms for the crop catalogue, fields, and planting records."""

from django import forms
from django.db.models import Min

from .models import Crop, Field, Planting


def _tidy_name(value):
    """Trim and collapse inner whitespace: "  Block   A " becomes "Block A"."""
    return " ".join(value.split())


class CropForm(forms.ModelForm):
    def clean_crop_name(self):
        return _tidy_name(self.cleaned_data["crop_name"])

    class Meta:
        model = Crop
        fields = ["crop_name", "maturity_days", "unit", "description"]
        labels = {
            "crop_name": "Crop name",
            "maturity_days": "Maturity period (days)",
            "unit": "Harvest and sales unit",
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
        }


class FieldForm(forms.ModelForm):
    def clean_field_name(self):
        return _tidy_name(self.cleaned_data["field_name"])

    class Meta:
        model = Field
        fields = ["field_name", "field_size", "notes"]
        labels = {
            "field_name": "Field, plot, or block name",
            "field_size": "Size (acres)",
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 4}),
        }


class PlantingForm(forms.ModelForm):
    harvest_complete = forms.BooleanField(
        required=False,
        label="Mark harvesting as complete",
        help_text="Use only when this planting has finished producing harvests.",
    )

    class Meta:
        model = Planting
        fields = [
            "crop",
            "field",
            "planting_qty_unit",
            "quantity_planted",
            "planting_date",
            "notes",
            "harvest_complete",
        ]

        widgets = {
            "planting_date": forms.DateInput(
                attrs={
                    "type": "date",
                }
            ),
            "notes": forms.Textarea(
                attrs={
                    "rows": 4,
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk is None:
            self.fields.pop("harvest_complete")
        elif self.instance.harvests.exists():
            # Harvests and sales already point at this crop; changing it would
            # silently rewrite their history.
            self.fields["crop"].disabled = True
            self.fields["crop"].help_text = (
                "The crop cannot be changed once harvests are recorded."
            )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("harvest_complete") and self.instance.pk:
            if self.instance.abandoned:
                self.add_error(
                    "harvest_complete",
                    "This planting is marked as failed or abandoned, so it cannot "
                    "also be fully harvested.",
                )
            elif not self.instance.harvests.exists():
                self.add_error(
                    "harvest_complete",
                    "Record at least one harvest first. If the crop failed, use "
                    "\"Mark as failed / abandoned\" on the planting page instead.",
                )
        planting_date = cleaned_data.get("planting_date")
        if self.instance.pk and planting_date:
            earliest = self.instance.harvests.aggregate(first=Min("harvesting_date"))["first"]
            if earliest and planting_date > earliest:
                self.add_error(
                    "planting_date",
                    f"Harvests are already recorded from {earliest:%d %b %Y}; "
                    "the planting date cannot be after that.",
                )
        return cleaned_data