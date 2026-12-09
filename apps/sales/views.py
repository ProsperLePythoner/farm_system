"""Permission-checked order pages with atomic save of order and its line items."""

import csv
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Prefetch, Q, Sum
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseBadRequest, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import CreateView, DeleteView, DetailView, ListView, TemplateView, UpdateView
from django.contrib import messages
from django.utils import timezone
from django.utils.formats import date_format
from config.view_mixins import ProtectedDeleteMixin
from .audit import order_audit_snapshot, payment_audit_snapshot, record_financial_audit
from .audit_story import build_audit_story
from .stock import StockShortfall, lock_harvests, requested_from_items, stock_problems
from .forms import (
    FinancialAuditFilterForm,
    OrderFilterForm,
    OrderForm,
    OrderItemFormSet,
    PaymentForm,
    PaymentRegisterFilterForm,
    SalesReportPeriodForm,
)
from .models import FinancialAuditLog, Order, OrderItem, Payment
from .reports import build_sales_report, reporting_period


class _CSVBuffer:
    def write(self, value):
        return value


def _csv_response(filename, headers, rows):
    def generate_csv():
        writer = csv.writer(_CSVBuffer())
        yield "\ufeff"
        yield writer.writerow(headers)
        for row in rows:
            yield writer.writerow(_safe_csv_row(row))

    response = StreamingHttpResponse(
        generate_csv(),
        content_type="text/csv; charset=utf-8",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _safe_csv_row(row):
    safe_row = []
    for value in row:
        if isinstance(value, str):
            first_non_whitespace = value.lstrip(" \t\r\n")[:1]
            if value[:1] in {"\t", "\r", "\n"} or first_non_whitespace in {"=", "+", "-", "@"}:
                value = f"'{value}"
        safe_row.append(value)
    return safe_row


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
            params = self.request.GET.copy()
            if "period" not in params:
                params["period"] = (
                    "custom"
                    if "start_date" in params or "end_date" in params
                    else "this_month"
                )
            self._filter_form = OrderFilterForm(
                params,
            )
        return self._filter_form

    def get_reporting_period(self):
        if not hasattr(self, "_reporting_period"):
            self._today = timezone.localdate()
            form = self.get_filter_form()
            self._reporting_period = None
            if form.is_valid():
                self._reporting_period = reporting_period(
                    form.cleaned_data["period"],
                    form.cleaned_data.get("start_date"),
                    form.cleaned_data.get("end_date"),
                    self._today,
                )
        return self._reporting_period

    def get_queryset(self):
        can_view_payments = self.request.user.has_perm("sales.view_payment")
        if can_view_payments:
            orders = Order.objects.select_related("customer").with_totals()
        else:
            orders = Order.objects.select_related("customer")

        filter_form = self.get_filter_form()
        period = self.get_reporting_period()
        if period is None:
            return orders.none()

        cleaned = filter_form.cleaned_data
        orders = orders.filter(order_date__range=(period.start, period.end))
        if cleaned.get("customer"):
            orders = orders.filter(customer=cleaned["customer"])
        payment = cleaned.get("payment")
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
        period = self.get_reporting_period()
        selected_period = filter_form["period"].value() or "this_month"
        period_ranges = {
            key: _period_explanation(reporting_period(key, None, None, self._today))
            for key, _label in SalesReportPeriodForm.PERIOD_CHOICES
            if key != "custom"
        }
        context["selected_period"] = selected_period
        context["period_ranges"] = period_ranges
        if period:
            context["period_explanation"] = _period_explanation(period)
        elif selected_period == "custom":
            context["period_explanation"] = "Choose valid start and end dates for this custom period."
        else:
            context["period_explanation"] = period_ranges.get(selected_period, "")

        params = self.request.GET.copy()
        params.pop("page", None)
        if not self.request.user.has_perm("sales.view_payment"):
            params.pop("payment", None)
        context["pagination_query"] = params.urlencode()

        applied_filters = []
        if filter_form.is_valid():
            cleaned = filter_form.cleaned_data
            period_labels = dict(SalesReportPeriodForm.PERIOD_CHOICES)
            if selected_period in period_labels:
                applied_filters.append(period_labels[selected_period])
            if selected_period == "custom" and period:
                applied_filters.append(f"From {period.start.isoformat()}")
                applied_filters.append(f"Through {period.end.isoformat()}")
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
        # "No orders match these filters" only makes sense when orders exist at
        # all. The default "This month" filter is always applied, so it cannot be
        # used to decide this; a brand-new system must say "No orders yet".
        context["filters_active"] = Order.objects.exists()
        return context


class OrderExportView(OrderListView):
    def get(self, request, *args, **kwargs):
        filter_form = self.get_filter_form()
        if filter_form.is_bound and not filter_form.is_valid():
            return HttpResponseBadRequest("Invalid sales order filters.")

        can_view_payments = request.user.has_perm("sales.view_payment")
        queryset = self.get_queryset().prefetch_related(
            Prefetch(
                "items",
                queryset=OrderItem.objects.select_related("crop").order_by("pk"),
            )
        )
        headers = [
            "record_type",
            "order_id",
            "customer_name",
            "order_date",
            "payment_due_date",
            "total_amount",
        ]
        if can_view_payments:
            headers.extend(("total_paid", "outstanding_balance", "payment_status"))
        headers.append("created_date")
        headers.extend(("item_crop", "item_quantity", "item_unit", "item_unit_price", "item_line_total"))

        def order_rows():
            status_labels = {
                "pending": "Unpaid",
                "partial": "Partially paid",
                "paid": "Paid",
            }
            for order in queryset.iterator(chunk_size=500):
                row = [
                    "order",
                    order.pk,
                    order.customer.customer_name,
                    order.order_date.isoformat(),
                    order.payment_due_date.isoformat() if order.payment_due_date else "",
                    order.total_amount,
                ]
                if can_view_payments:
                    row.extend((
                        order.total_paid,
                        order.outstanding_balance,
                        status_labels[order.status],
                    ))
                row.append(timezone.localtime(order.created_at).date().isoformat())
                row.extend(("", "", "", "", ""))
                yield row

                for item in order.items.all():
                    item_row = ["item", order.pk] + [""] * (len(headers) - 2)
                    item_row[-5:] = [
                        item.crop.crop_name,
                        item.quantity,
                        item.unit,
                        item.unit_price,
                        item.line_total,
                    ]
                    yield item_row

        return _csv_response(
            f"sales-orders-{timezone.localdate().isoformat()}.csv",
            headers,
            order_rows(),
        )


class SalesReportView(PermissionRequiredMixin, TemplateView):
    permission_required = (
        "sales.view_order",
        "sales.view_orderitem",
        "customers.view_customer",
    )
    template_name = "sales/report.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        if "period" not in params:
            params["period"] = "this_month"
        form = SalesReportPeriodForm(params)
        today = timezone.localdate()
        selected_period = form["period"].value() or "this_month"
        preset_periods = (
            "this_month",
            "previous_month",
            "this_quarter",
            "this_year",
            "previous_year",
        )
        period_ranges = {
            key: _period_explanation(reporting_period(key, None, None, today))
            for key in preset_periods
        }

        context["period_form"] = form
        context["report"] = None
        context["selected_period"] = selected_period
        context["period_ranges"] = period_ranges
        if form.is_valid():
            period = reporting_period(
                form.cleaned_data["period"],
                form.cleaned_data.get("start_date"),
                form.cleaned_data.get("end_date"),
                today,
            )
            context["report"] = build_sales_report(
                period,
                user=self.request.user,
            )
            context["period_explanation"] = _period_explanation(period)
        elif selected_period == "custom":
            context["period_explanation"] = "Choose valid start and end dates for this period."
        else:
            context["period_explanation"] = period_ranges.get(selected_period, "")
        return context


def _period_explanation(period):
    start = f"{period.start:%B} {period.start.day}, {period.start.year}"
    end = f"{period.end:%B} {period.end.day}, {period.end.year}"
    return f"Showing {start} – {end}"


class SalesReportExportView(SalesReportView):
    def get(self, request, *args, **kwargs):
        report = self.get_context_data()["report"]
        if report is None:
            return HttpResponseBadRequest("Invalid sales report period.")

        include_payments = report.payment_count is not None
        headers = [
            "record_type",
            "reporting_period_start",
            "reporting_period_end",
            "metric",
            "value",
            "crop",
            "quantity_sold",
            "unit",
            "sales_value",
            "share_percent",
            "month",
            "sales",
        ]
        if include_payments:
            headers.append("collections")

        filename = (
            f"sales-report-{report.period.start.isoformat()}-"
            f"to-{report.period.end.isoformat()}.csv"
        )
        rows = []

        def period_row(record_type, metric="", value="", crop="", quantity="", unit="",
                       sales_value="", share_percent="", month="", sales="", collections=""):
            row = [
                record_type,
                report.period.start.isoformat(),
                report.period.end.isoformat(),
                metric,
                value,
                crop,
                quantity,
                unit,
                sales_value,
                share_percent,
                month,
                sales,
            ]
            if include_payments:
                row.append(collections)
            return row

        summary_metrics = [
            ("Total sales", report.total_sales),
            ("Order count", report.order_count),
            ("Average order value", report.average_order_value),
        ]
        if include_payments:
            summary_metrics.extend((
                ("Total collections", report.collections_total),
                ("Payment count", report.payment_count),
                ("Current outstanding on period orders", report.current_period_outstanding),
                ("Outstanding as of period end", report.outstanding_as_of_end),
                ("Overdue as of period end", report.overdue_as_of_end),
            ))
        for metric, value in summary_metrics:
            rows.append(period_row("summary", metric=metric, value=value))

        for crop in report.crop_breakdown:
            rows.append(period_row(
                "crop",
                crop=crop["crop__crop_name"],
                quantity=crop["quantity_sold"],
                unit=crop["unit"],
                sales_value=crop["sales_value"],
                share_percent=crop["share_percent"],
            ))

        for month in report.monthly_trend:
            rows.append(period_row(
                "monthly",
                month=month["month"].isoformat(),
                sales=month["sales"],
                collections=month["collections"] if include_payments else "",
            ))

        return _csv_response(filename, headers, rows)


class PaymentRegisterView(PermissionRequiredMixin, ListView):
    permission_required = (
        "sales.view_payment",
        "sales.view_order",
        "sales.view_orderitem",
        "customers.view_customer",
    )
    model = Payment
    template_name = "sales/payment_register.html"
    context_object_name = "payments"
    paginate_by = 25

    def get_filter_form(self):
        if not hasattr(self, "_filter_form"):
            params = self.request.GET.copy()
            if "period" not in params:
                params["period"] = "this_month"
            self._filter_form = PaymentRegisterFilterForm(
                params,
            )
        return self._filter_form

    def get_reporting_period(self):
        if not hasattr(self, "_reporting_period"):
            self._today = timezone.localdate()
            form = self.get_filter_form()
            self._reporting_period = None
            if form.is_valid():
                self._reporting_period = reporting_period(
                    form.cleaned_data["period"],
                    form.cleaned_data.get("start_date"),
                    form.cleaned_data.get("end_date"),
                    self._today,
                )
        return self._reporting_period

    def get_queryset(self):
        payments = Payment.objects.select_related("order__customer")
        filter_form = self.get_filter_form()
        period = self.get_reporting_period()
        if period is None:
            return payments.none()

        cleaned = filter_form.cleaned_data
        payments = payments.filter(
            payment_date__range=(period.start, period.end),
        )
        if cleaned.get("customer"):
            payments = payments.filter(order__customer=cleaned["customer"])
        if cleaned.get("order"):
            payments = payments.filter(order_id=cleaned["order"])

        search = cleaned.get("search", "").strip()
        if search:
            search_query = Q(order__customer__customer_name__icontains=search)
            reference = search.removeprefix("#")
            if reference.isdecimal() and int(reference) <= 2147483647:
                search_query |= Q(order_id=int(reference))
            payments = payments.filter(search_query)

        return payments.order_by("-payment_date", "-pk")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        filter_form = self.get_filter_form()
        context["filter_form"] = filter_form
        period = self.get_reporting_period()
        selected_period = filter_form["period"].value() or "this_month"
        today = self._today
        period_ranges = {
            key: _period_explanation(reporting_period(key, None, None, today))
            for key, _label in SalesReportPeriodForm.PERIOD_CHOICES
            if key != "custom"
        }
        context["selected_period"] = selected_period
        context["period_ranges"] = period_ranges
        if period:
            context["period_explanation"] = _period_explanation(period)
        elif selected_period == "custom":
            context["period_explanation"] = "Choose valid start and end dates for this period."
        else:
            context["period_explanation"] = period_ranges.get(selected_period, "")
        context["payment_total"] = self.object_list.aggregate(
            total=Sum("amount_paid"),
        )["total"] or Decimal("0.00")

        params = self.request.GET.copy()
        params.pop("page", None)
        context["pagination_query"] = params.urlencode()
        # Same rule as the order list: the default period is always applied, so
        # only the existence of payments decides between "none match" and "none yet".
        context["filters_active"] = Payment.objects.exists()
        return context


class PaymentRegisterExportView(PaymentRegisterView):
    def get(self, request, *args, **kwargs):
        if not self.get_filter_form().is_valid():
            return HttpResponseBadRequest("Invalid payment register filters.")

        queryset = self.get_queryset()
        total = queryset.aggregate(total=Sum("amount_paid"))["total"] or Decimal("0.00")
        def payment_rows():
            for payment in queryset.iterator(chunk_size=1000):
                yield (
                    "payment",
                    payment.pk,
                    payment.payment_date.isoformat(),
                    payment.order.customer.customer_name,
                    f"#{payment.order_id}",
                    payment.amount_paid,
                    timezone.localtime(payment.created_at).date().isoformat(),
                )
            yield ("total", "", "", "", "", total, "")

        return _csv_response(
            f"payment-register-{timezone.localdate().isoformat()}.csv",
            (
                "record_type",
                "payment_id",
                "payment_date",
                "customer_name",
                "order_reference",
                "amount_paid",
                "created_date",
            ),
            payment_rows(),
        )


class FinancialAuditView(PermissionRequiredMixin, ListView):
    permission_required = "sales.view_sales_audit"
    model = FinancialAuditLog
    template_name = "sales/financial_audit.html"
    context_object_name = "audit_entries"
    paginate_by = 50

    def get_filter_form(self):
        if not hasattr(self, "_filter_form"):
            params = self.request.GET.copy()
            if "period" not in params:
                params["period"] = (
                    "custom"
                    if "start_date" in params or "end_date" in params
                    else "this_month"
                )
            self._filter_form = FinancialAuditFilterForm(
                params,
            )
        return self._filter_form

    def get_reporting_period(self):
        if not hasattr(self, "_reporting_period"):
            self._today = timezone.localdate()
            form = self.get_filter_form()
            self._reporting_period = None
            if form.is_valid():
                self._reporting_period = reporting_period(
                    form.cleaned_data["period"],
                    form.cleaned_data.get("start_date"),
                    form.cleaned_data.get("end_date"),
                    self._today,
                )
        return self._reporting_period

    def get_queryset(self):
        queryset = FinancialAuditLog.objects.select_related(
            "actor",
            "customer",
            "order",
        )
        form = self.get_filter_form()
        period = self.get_reporting_period()
        if period is None:
            return queryset.none()

        filters = form.cleaned_data
        queryset = queryset.filter(
            created_at__date__range=(period.start, period.end),
        )
        if filters.get("actor"):
            queryset = queryset.filter(actor=filters["actor"])
        if filters.get("action"):
            queryset = queryset.filter(action=filters["action"])
        if filters.get("record_type"):
            queryset = queryset.filter(record_type=filters["record_type"])
        if filters.get("customer"):
            queryset = queryset.filter(customer_identifier=str(filters["customer"].pk))
        if filters.get("order_identifier"):
            queryset = queryset.filter(
                order_identifier=str(filters["order_identifier"]),
            )
        return queryset

    @staticmethod
    def _group_by_day(entries):
        """Group the (already newest-first) entries under Today / Yesterday / date."""
        today = timezone.localdate()
        days = []
        for entry in entries:
            day = timezone.localtime(entry.created_at).date()
            if not days or days[-1]["date"] != day:
                if day == today:
                    label = "Today"
                elif day == today - timedelta(days=1):
                    label = "Yesterday"
                else:
                    label = date_format(day, "l, j F Y")
                days.append({"date": day, "label": label, "entries": []})
            days[-1]["entries"].append(entry)
        return days

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        for entry in context["audit_entries"]:
            entry.story = build_audit_story(entry)
        context["audit_days"] = self._group_by_day(context["audit_entries"])
        context["audit_summary"] = self.object_list.aggregate(
            total=Count("pk"),
            added=Count("pk", filter=Q(action=FinancialAuditLog.ACTION_CREATED)),
            changed=Count("pk", filter=Q(action=FinancialAuditLog.ACTION_UPDATED)),
            removed=Count("pk", filter=Q(action=FinancialAuditLog.ACTION_DELETED)),
            people=Count("actor_username", distinct=True),
        )
        params = self.request.GET.copy()
        params.pop("page", None)
        form = self.get_filter_form()
        period = self.get_reporting_period()
        selected_period = form["period"].value() or "this_month"
        context["filter_form"] = form
        context["selected_period"] = selected_period
        context["period_ranges"] = {
            key: _period_explanation(reporting_period(key, None, None, self._today))
            for key, _label in SalesReportPeriodForm.PERIOD_CHOICES
            if key != "custom"
        }
        if period:
            context["period_explanation"] = _period_explanation(period)
        elif selected_period == "custom":
            context["period_explanation"] = "Choose valid start and end dates for this custom period."
        else:
            context["period_explanation"] = context["period_ranges"].get(selected_period, "")
        context["pagination_query"] = params.urlencode()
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


class OrderTotalBelowPaid(Exception):
    """An order edit would leave the total under what customers already paid."""

    def __init__(self, total, paid):
        super().__init__("Order total is below the amount already paid.")
        self.total = total
        self.paid = paid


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

        try:
            with transaction.atomic():
                return self._save_order(form, item_formset)
        except OrderTotalBelowPaid as exc:
            # The transaction above has been rolled back, so nothing was saved.
            form.add_error(
                None,
                f"New total (TSh {exc.total:,.0f}) is below the TSh {exc.paid:,.0f} "
                "already paid. Edit or delete the payments first.",
            )
            return self.form_invalid(form)
        except StockShortfall as exc:
            # Someone else sold from the same harvest first; nothing was saved.
            if self.object is not None and not Order.objects.filter(pk=self.object.pk).exists():
                self.object = None  # a brand-new order was rolled back
            form.add_error(
                None,
                "Not enough harvest stock. " + " ".join(exc.problems.values()),
            )
            return self.form_invalid(form)

    def _save_order(self, form, item_formset):
        is_create = self.object is None
        previous_values = None
        if not is_create:
            previous_order = Order.objects.select_for_update().select_related(
                "customer",
            ).get(pk=self.object.pk)
            previous_values = order_audit_snapshot(previous_order)
        # Lock the harvests being sold from, so two people saving at the same
        # moment cannot both take the last of the stock.
        lock_harvests({
            sub.cleaned_data["harvest"].pk
            for sub in item_formset.forms
            if sub.cleaned_data.get("harvest") and not sub.cleaned_data.get("DELETE")
        })
        self.object = form.save()
        item_formset.instance = self.object
        item_formset.save()
        problems = stock_problems(
            requested_from_items(self.object.items.order_by("pk")),
            exclude_order_id=self.object.pk,
        )
        if problems:
            raise StockShortfall(problems)
        if not is_create:
            # Checked under the row lock taken above, after the items are
            # saved, so a concurrent payment cannot slip past this check.
            fresh = Order.objects.with_totals().get(pk=self.object.pk)
            if fresh.annotated_balance < 0:
                raise OrderTotalBelowPaid(fresh.annotated_total, fresh.annotated_paid)
        new_values = order_audit_snapshot(self.object)
        if is_create:
            record_financial_audit(
                user=self.request.user,
                action=FinancialAuditLog.ACTION_CREATED,
                record_type=FinancialAuditLog.RECORD_ORDER,
                record_identifier=self.object.pk,
                customer=self.object.customer,
                order=self.object,
                new_values=new_values,
                description=f"Created sales order #{self.object.pk}.",
            )
        elif previous_values != new_values:
            record_financial_audit(
                user=self.request.user,
                action=FinancialAuditLog.ACTION_UPDATED,
                record_type=FinancialAuditLog.RECORD_ORDER,
                record_identifier=self.object.pk,
                customer=self.object.customer,
                order=self.object,
                previous_values=previous_values,
                new_values=new_values,
                description=f"Updated sales order #{self.object.pk}.",
            )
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

    def form_valid(self, form):
        if self.is_deletion_blocked():
            return super().form_valid(form)

        try:
            with transaction.atomic():
                Order.objects.select_for_update().filter(
                    pk=self.object.pk,
                ).values_list("pk").first()
                if self.is_deletion_blocked():
                    return super().form_valid(form)

                order = self.object
                snapshot = order_audit_snapshot(order)
                record_financial_audit(
                    user=self.request.user,
                    action=FinancialAuditLog.ACTION_DELETED,
                    record_type=FinancialAuditLog.RECORD_ORDER,
                    record_identifier=order.pk,
                    customer=order.customer,
                    order=order,
                    previous_values=snapshot,
                    description=f"Deleted sales order #{order.pk}.",
                )
                order.delete()
        except ProtectedError:
            messages.error(self.request, self.blocked_message)
            return self.render_to_response(
                self.get_context_data(delete_blocked=True),
                status=409,
            )

        messages.success(self.request, self.deleted_message)
        return redirect(self.get_success_url())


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
            record_financial_audit(
                user=self.request.user,
                action=FinancialAuditLog.ACTION_CREATED,
                record_type=FinancialAuditLog.RECORD_PAYMENT,
                record_identifier=self.object.pk,
                customer=self.order.customer,
                order=self.order,
                new_values=payment_audit_snapshot(self.object),
                description=f"Recorded payment #{self.object.pk} for order #{self.order.pk}.",
            )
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
        with transaction.atomic():
            Order.objects.select_for_update().filter(pk=self.order.pk).values_list("pk").first()
            fresh = Order.objects.with_totals().get(pk=self.order.pk)
            locked_payment = Payment.objects.select_for_update().get(pk=self.object.pk)
            original_amount = locked_payment.amount_paid
            available = fresh.outstanding_balance + original_amount
            if form.cleaned_data["amount_paid"] > available:
                form.add_error(
                    "amount_paid",
                    f"This is more than the available balance of TSh {available:,.2f}.",
                )
                self.order = Order.objects.select_related("customer").with_totals().get(pk=self.order.pk)
                return self.form_invalid(form)
            previous_values = payment_audit_snapshot(locked_payment)
            form.instance = locked_payment
            form.instance.amount_paid = form.cleaned_data["amount_paid"]
            form.instance.payment_date = form.cleaned_data["payment_date"]
            self.object = form.save()
            new_values = payment_audit_snapshot(self.object)
            if previous_values != new_values:
                record_financial_audit(
                    user=self.request.user,
                    action=FinancialAuditLog.ACTION_UPDATED,
                    record_type=FinancialAuditLog.RECORD_PAYMENT,
                    record_identifier=self.object.pk,
                    customer=self.order.customer,
                    order=self.order,
                    previous_values=previous_values,
                    new_values=new_values,
                    description=f"Updated payment #{self.object.pk} for order #{self.order.pk}.",
                )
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
        with transaction.atomic():
            Order.objects.select_for_update().filter(pk=self.order.pk).values_list("pk").first()
            payment = Payment.objects.select_for_update().get(pk=self.object.pk)
            payment_amount = payment.amount_paid
            record_financial_audit(
                user=self.request.user,
                action=FinancialAuditLog.ACTION_DELETED,
                record_type=FinancialAuditLog.RECORD_PAYMENT,
                record_identifier=payment.pk,
                customer=self.order.customer,
                order=self.order,
                previous_values=payment_audit_snapshot(payment),
                description=f"Deleted payment #{payment.pk} from order #{self.order.pk}.",
            )
            payment.delete()
        messages.success(
            self.request,
            f"Payment of TSh {payment_amount:,.2f} deleted from order #{self.order.pk}.",
        )
        return redirect("sales:order-detail", pk=self.order.pk)
