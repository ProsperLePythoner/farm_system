"""Permission-checked harvest listing and planting-specific record workflows."""

from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from apps.crops.models import Planting
from django.contrib.messages.views import SuccessMessageMixin
from django.contrib.auth.mixins import PermissionRequiredMixin
from config.view_mixins import ProtectedDeleteMixin

from .forms import HarvestForm
from .models import Harvest


class HarvestListView(PermissionRequiredMixin, ListView):
    """Show actual harvest rows and plantings whose expected window has not ended."""

    permission_required = (
        "harvests.view_harvest",
        "crops.view_planting",
        "crops.view_crop",
        "crops.view_field",
    )
    model = Harvest
    template_name = "harvests/harvest_list.html"
    context_object_name = "harvests"
    paginate_by = 25

    def get_queryset(self):
        return Harvest.objects.select_related(
            "planting__crop",
            "planting__field",
        )

    def get_context_data(self, **kwargs):
        """Keep started-but-not-ended windows visible and order by expected date."""
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        context["upcoming_plantings"] = list(
            Planting.objects
            .select_related("crop", "field")
            .with_harvest_window()
            # Fully harvested or abandoned plantings are not upcoming work.
            .filter(window_end__gte=today, harvest_complete=False, abandoned=False)
            .order_by("window_start", "pk")
        )
        return context


class HarvestCreateView(PermissionRequiredMixin, SuccessMessageMixin, CreateView):
    """Create a harvest attached to the planting named in the URL."""

    permission_required = (
        "harvests.add_harvest",
        "crops.view_planting",
        "crops.view_crop",
        "crops.view_field",
    )
    model = Harvest
    form_class = HarvestForm
    template_name = "harvests/harvest_form.html"
    success_message = "Harvest recorded."

    def dispatch(self, request, *args, **kwargs):
        self.planting = get_object_or_404(
            Planting.objects.select_related("crop", "field"),
            pk=kwargs["planting_pk"],
        )
        if self.planting.abandoned:
            messages.error(
                request,
                "This planting is marked as failed or abandoned, so harvests cannot be "
                "recorded for it.",
            )
            return redirect("crops:planting-detail", pk=self.planting.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = Harvest(planting=self.planting)
        return kwargs

    def form_valid(self, form):
        """Set the planting and preserve the crop's unit on this harvest record."""
        form.instance.planting = self.planting
        form.instance.unit = self.planting.crop.unit
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["planting"] = self.planting
        return context

    def get_success_url(self):
        return reverse("crops:planting-detail", kwargs={"pk": self.planting.pk})


class HarvestUpdateView(PermissionRequiredMixin, SuccessMessageMixin, UpdateView):
    permission_required = (
        "harvests.change_harvest",
        "crops.view_planting",
        "crops.view_crop",
        "crops.view_field",
    )
    model = Harvest
    form_class = HarvestForm
    template_name = "harvests/harvest_form.html"
    context_object_name = "harvest"
    success_message = "Harvest updated."

    def get_queryset(self):
        return Harvest.objects.select_related("planting__crop", "planting__field")

    def form_valid(self, form):
        # Re-check under a row lock: a sale saved a moment ago must not be
        # undercut by this edit (sales lock the same harvest row).
        with transaction.atomic():
            locked = Harvest.objects.select_for_update().get(pk=self.object.pk)
            sold = locked.sold_quantity_excluding()
            if form.cleaned_data["quantity_harvested"] < sold:
                form.add_error(
                    "quantity_harvested",
                    f"{sold:,.2f} {locked.unit} of this harvest has already been sold, "
                    "so the quantity cannot be lowered below that.",
                )
                return self.form_invalid(form)
            return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["planting"] = self.object.planting
        return context

    def get_success_url(self):
        return reverse(
            "crops:planting-detail",
            kwargs={"pk": self.object.planting_id},
        )


class HarvestDeleteView(PermissionRequiredMixin, ProtectedDeleteMixin, DeleteView):
    """Protect harvests already referenced by order items."""

    permission_required = (
        "harvests.delete_harvest",
        "crops.view_planting",
        "crops.view_crop",
        "crops.view_field",
    )
    model = Harvest
    template_name = "harvests/harvest_confirm_delete.html"
    context_object_name = "harvest"
    blocked_message = "This harvest is referenced by a sale and cannot be deleted."
    deleted_message = "Harvest deleted."

    def get_queryset(self):
        return Harvest.objects.select_related("planting__crop", "planting__field")

    def get_success_url(self):
        return reverse(
            "crops:planting-detail",
            kwargs={"pk": self.object.planting_id},
        )

    def is_deletion_blocked(self):
        return self.object.order_items.exists()
