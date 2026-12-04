"""Model forms for the crop catalogue, fields, and planting records."""

from django import forms
from .models import Crop, Field, Planting


class CropForm(forms.ModelForm):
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