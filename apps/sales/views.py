"""Permission-checked order pages with atomic save of order and its line items."""

from django.db import transaction
from django.db.models import Prefetch
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView
from django.contrib import messages

from config.view_mixins import ProtectedDeleteMixin
from .forms import OrderFilterForm, OrderForm, OrderItemFormSet, PaymentForm
from .models import Order, OrderItem, Payment


class OrderListView(PermissionRequiredMixin, ListView):
    permission_required = (
        "sales.view_order",
        "sales.view_orderitem",
        "customers.view_customer",
    )
    model = Order
    template_name = "sales/order_list.html"
    context_object_name = "orders"
    paginate_by = 25

    def get_filter_form(self):
        if not hasattr(self, "_filter_form"):
            self._filter_form = OrderFilterForm(
                self.request.GET if self.request.GET else None,
                prefix=None,
            )
        return self._filter_form

    def get_queryset(self):
        can_view_payments = self.request.user.has_perm("sales.view_payment")
        if can_view_payments:
            orders = Order.objects.select_related("customer").with_totals()
        else:
            orders = Order.objects.select_related("customer")

        filter_form = self.get_filter_form()
        if filter_form.is_valid():
            cleaned = filter_form.cleaned_data
            start_date = cleaned.get("start_date")
            end_date = cleaned.get("end_date")
            customer = cleaned.get("customer")
            payment = cleaned.get("payment")

            if start_date:
                orders = orders.filter(order_date__gte=start_date)
            if end_date:
                orders = orders.filter(order_date__lte=end_date)
            if customer:
                orders = orders.filter(customer=customer)
            if can_view_payments and payment:
                if payment == "unpaid":
                    orders = orders.filter(annotated_balance__gt=0)
                elif payment == "partial":
                    orders = orders.filter(
                        annotated_balance__gt=0,
                        annotated_paid__gt=0,
                    )
                elif payment == "paid":
                    orders = orders.filter(annotated_balance__lte=0)

        return orders.order_by("-order_date", "-pk")

    @property
    def payment_filter(self):
        if not self.request.user.has_perm("sales.view_payment"):
            return ""
        value = self.request.GET.get("payment", "")
        return value if value in {"unpaid", "partial", "paid"} else ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        filter_form = self.get_filter_form()
        context["filter_form"] = filter_form
        context["payment_filter"] = self.payment_filter

        params = self.request.GET.copy()
        params.pop("page", None)
        if not self.request.user.has_perm("sales.view_payment"):
            params.pop("payment", None)
        context["pagination_query"] = params.urlencode()

        applied_filters = []
        if filter_form.is_valid():
            cleaned = filter_form.cleaned_data
            if cleaned.get("start_date"):
                applied_filters.append(f"From {cleaned['start_date'].isoformat()}")
            if cleaned.get("end_date"):
                applied_filters.append(f"Through {cleaned['end_date'].isoformat()}")
            if cleaned.get("customer"):
                applied_filters.append(f"Customer: {cleaned['customer']}")
            if self.payment_filter:
                labels = {
                    "unpaid": "Unpaid or partially paid",
                    "partial": "Partially paid",
                    "paid": "Fully paid",
                }
                applied_filters.append(labels[self.payment_filter])
        context["applied_filters"] = applied_filters
        context["filters_active"] = bool(
            context["applied_filters"]
            or (filter_form.is_bound and not filter_form.is_valid())
        )
        return context


class OrderDetailView(PermissionRequiredMixin, DetailView):
    permission_required = (
        "sales.view_order",
        "sales.view_orderitem",
        "customers.view_customer",
        "crops.view_crop",
        "harvests.view_harvest",
    )
    model = Order
    template_name = "sales/order_detail.html"
    context_object_name = "order"

    def get_queryset(self):
        # One joined query for items instead of several separate ones.
        items = OrderItem.objects.select_related(
            "crop", "harvest__planting__field"
        ).order_by("pk")
        payments = Payment.objects.order_by("-payment_date", "-pk")
        return (
            Order.objects
            .select_related("customer")
            .prefetch_related(
                Prefetch("items", queryset=items),
                Prefetch("payments", queryset=payments),
            )
        )


class OrderFormsetViewMixin:
    """Share inline-item formset handling between order create and edit views."""

    def get_item_formset(self):
        instance = self.object if getattr(self, "object", None) else Order()
        return OrderItemFormSet(
            data=self.request.POST if self.request.method == "POST" else None,
            instance=instance,
            prefix="items",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("item_formset", self.get_item_formset())
        return context

    def form_valid(self, form):
        """Save the parent and items together so invalid items cannot leave a partial order."""
        item_formset = self.get_item_formset()
        if not item_formset.is_valid():
            return self.form_invalid(form)

        with transaction.atomic():
            self.object = form.save()
            item_formset.instance = self.object
            item_formset.save()
        messages.success(self.request, self.success_message)
        return redirect(self.get_success_url())


class OrderCreateView(PermissionRequiredMixin, OrderFormsetViewMixin, CreateView):
    permission_required = (
        "sales.add_order",
        "sales.add_orderitem",
        "customers.view_customer",
        "harvests.view_harvest",
        "crops.view_crop",
    )
    model = Order
    form_class = OrderForm
    template_name = "sales/order_form.html"
    success_message = "Order created."

    def get_success_url(self):
        return reverse("sales:order-detail", kwargs={"pk": self.object.pk})


class OrderUpdateView(PermissionRequiredMixin, OrderFormsetViewMixin, UpdateView):
    permission_required = (
        "sales.change_order",
        "sales.change_orderitem",
        "customers.view_customer",
        "harvests.view_harvest",
        "crops.view_crop",
    )
    model = Order
    form_class = OrderForm
    template_name = "sales/order_form.html"
    context_object_name = "order"
    success_message = "Order updated."

    def get_queryset(self):
        return Order.objects.select_related("customer").prefetch_related("items")

    def get_success_url(self):
        return reverse("sales:order-detail", kwargs={"pk": self.object.pk})


class OrderDeleteView(PermissionRequiredMixin, ProtectedDeleteMixin, DeleteView):
    """Prevent deleting orders whose payment history must be retained."""

    permission_required = ("sales.delete_order", "sales.delete_orderitem")
    model = Order
    template_name = "sales/order_confirm_delete.html"
    context_object_name = "order"
    success_url = reverse_lazy("sales:order-list")
    blocked_message = "This order has payment history and cannot be deleted."
    deleted_message = "Order deleted."

    def get_queryset(self):
        return Order.objects.select_related("customer").prefetch_related("items")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["has_payments"] = self.is_deletion_blocked()
        return context

    def is_deletion_blocked(self):
        return self.object.payments.exists()


class PaymentCreateView(PermissionRequiredMixin, CreateView):
    """Record a payment installment on one order."""

    permission_required = (
        "sales.add_payment",
        "sales.view_payment",
        "sales.view_order",
        "sales.view_orderitem",
        "customers.view_customer",
    )
    model = Payment
    form_class = PaymentForm
    template_name = "sales/payment_form.html"

    def dispatch(self, request, *args, **kwargs):
        # Permission is checked first; only then is the order looked up, so
        # unauthorised users learn nothing about which orders exist.
        if not self.has_permission():
            return super().dispatch(request, *args, **kwargs)
        self.order = get_object_or_404(
            Order.objects.select_related("customer").with_totals(),
            pk=kwargs["pk"],
        )
        if self.order.outstanding_balance <= 0:
            messages.info(request, "This order is already fully paid.")
            return redirect("sales:order-detail", pk=self.order.pk)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["order"] = self.order
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["order"] = self.order
        return context

    def form_valid(self, form):
        """Re-check the balance under a row lock, then save.

        Two people recording a payment for the same order at the same moment
        would otherwise both pass the form's balance check against the same
        old balance and together overpay. Locking the order row makes the
        second request wait, then see the first payment.
        """
        with transaction.atomic():
            Order.objects.select_for_update().filter(pk=self.order.pk).values_list("pk").first()
            fresh = Order.objects.with_totals().get(pk=self.order.pk)
            if form.cleaned_data["amount_paid"] > fresh.outstanding_balance:
                form.add_error(
                    "amount_paid",
                    f"Another payment was just recorded. The outstanding balance is now TSh {fresh.outstanding_balance:,.2f}.",
                )
                self.order = Order.objects.select_related("customer").with_totals().get(pk=self.order.pk)
                return self.form_invalid(form)
            form.instance.order_id = self.order.pk
            self.object = form.save()
        messages.success(
            self.request,
            f"Payment of TSh {self.object.amount_paid:,.2f} recorded for order #{self.order.pk}.",
        )
        return redirect("sales:order-detail", pk=self.order.pk)


class PaymentUpdateView(PermissionRequiredMixin, UpdateView):
    """Edit a payment while keeping it constrained to its parent order."""

    permission_required = (
        "sales.change_payment",
        "sales.view_payment",
        "sales.view_order",
        "sales.view_orderitem",
        "customers.view_customer",
    )
    model = Payment
    form_class = PaymentForm
    template_name = "sales/payment_form.html"
    context_object_name = "payment"

    def dispatch(self, request, *args, **kwargs):
        if not self.has_permission():
            return super().dispatch(request, *args, **kwargs)
        self.order = get_object_or_404(
            Order.objects.select_related("customer").with_totals(),
            pk=kwargs["pk"],
        )
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        return get_object_or_404(
            Payment.objects.select_related("order"),
            pk=self.kwargs["payment_pk"],
            order_id=self.kwargs["pk"],
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["order"] = self.order
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["order"] = self.order
        context["editing_payment"] = True
        return context

    def form_valid(self, form):
        original_amount = form.original_amount
        with transaction.atomic():
            Order.objects.select_for_update().filter(pk=self.order.pk).values_list("pk").first()
            fresh = Order.objects.with_totals().get(pk=self.order.pk)
            available = fresh.outstanding_balance + original_amount
            if form.cleaned_data["amount_paid"] > available:
                form.add_error(
                    "amount_paid",
                    f"This is more than the available balance of TSh {available:,.2f}.",
                )
                self.order = Order.objects.select_related("customer").with_totals().get(pk=self.order.pk)
                return self.form_invalid(form)
            self.object = form.save()
        messages.success(
            self.request,
            f"Payment of TSh {self.object.amount_paid:,.2f} updated for order #{self.order.pk}.",
        )
        return redirect("sales:order-detail", pk=self.order.pk)


class PaymentDeleteView(PermissionRequiredMixin, DeleteView):
    """Show a confirmation page and delete a payment with an explicit POST."""

    permission_required = (
        "sales.delete_payment",
        "sales.view_payment",
        "sales.view_order",
        "sales.view_orderitem",
        "customers.view_customer",
    )
    model = Payment
    template_name = "sales/payment_confirm_delete.html"
    context_object_name = "payment"

    def dispatch(self, request, *args, **kwargs):
        if not self.has_permission():
            return super().dispatch(request, *args, **kwargs)
        self.order = get_object_or_404(
            Order.objects.select_related("customer").with_totals(),
            pk=kwargs["pk"],
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Payment.objects.select_related("order").filter(order_id=self.kwargs["pk"])

    def get_object(self, queryset=None):
        return get_object_or_404(
            self.get_queryset(),
            pk=self.kwargs["payment_pk"],
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["order"] = self.order
        return context

    def form_valid(self, form):
        payment_amount = self.object.amount_paid
        with transaction.atomic():
            Order.objects.select_for_update().filter(pk=self.order.pk).values_list("pk").first()
            self.object.delete()
        messages.success(
            self.request,
            f"Payment of TSh {payment_amount:,.2f} deleted from order #{self.order.pk}.",
        )
        return redirect("sales:order-detail", pk=self.order.pk)
