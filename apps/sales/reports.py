"""Database-backed sales report calculations."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Count, ExpressionWrapper, F, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from .models import MONEY, Order, OrderItem, Payment


ZERO = Decimal("0.00")


def _line_total_expression():
    return ExpressionWrapper(
        F("quantity") * F("unit_price"),
        output_field=MONEY,
    )


@dataclass(frozen=True)
class ReportingPeriod:
    start: date
    end: date
    label: str


@dataclass
class SalesReport:
    period: ReportingPeriod
    total_sales: Decimal
    order_count: int
    average_order_value: Decimal
    crop_breakdown: list[dict]
    monthly_trend: list[dict]
    has_sales: bool
    collections_total: Decimal | None = None
    payment_count: int | None = None
    current_period_outstanding: Decimal | None = None
    outstanding_as_of_end: Decimal | None = None
    overdue_as_of_end: Decimal | None = None
    has_collections: bool = False


def reporting_period(period: str, start: date | None, end: date | None, today=None) -> ReportingPeriod:
    """Resolve a validated period selector into inclusive calendar dates."""
    today = today or timezone.localdate()
    current_month = today.replace(day=1)

    if period == "this_month":
        start, end = current_month, today
    elif period == "previous_month":
        previous_end = date.fromordinal(current_month.toordinal() - 1)
        start = previous_end.replace(day=1)
        end = previous_end
    elif period == "this_quarter":
        quarter_month = ((today.month - 1) // 3) * 3 + 1
        start, end = today.replace(month=quarter_month, day=1), today
    elif period == "this_year":
        start, end = today.replace(month=1, day=1), today
    elif period == "previous_year":
        start = date(today.year - 1, 1, 1)
        end = date(today.year - 1, 12, 31)
    elif period == "custom":
        if start is None or end is None:
            raise ValueError("Custom reporting periods require both dates.")
    else:
        raise ValueError("Unknown reporting period.")

    start_label = f"{start:%b} {start.day}, {start.year}"
    end_label = f"{end:%b} {end.day}, {end.year}"
    return ReportingPeriod(start, end, f"{start_label} – {end_label}")


def _month_starts(start: date, end: date) -> list[date]:
    month = start.replace(day=1)
    final = end.replace(day=1)
    months = []
    while month <= final:
        months.append(month)
        if month.month == 12:
            month = month.replace(year=month.year + 1, month=1)
        else:
            month = month.replace(month=month.month + 1)
    return months


def build_sales_report(period: ReportingPeriod, user) -> SalesReport:
    """Calculate an authorized report using independent order/payment date ranges."""
    include_payments = user.has_perm("sales.view_payment")
    orders = Order.objects.filter(
        order_date__range=(period.start, period.end),
    )
    sales_items = OrderItem.objects.filter(
        order__order_date__range=(period.start, period.end),
    )
    sales_total = sales_items.aggregate(total=Sum(_line_total_expression()))["total"] or ZERO
    order_count = orders.count()
    average = sales_total / order_count if order_count else ZERO

    crop_rows = list(
        sales_items.values("crop__crop_name", "unit")
        .annotate(
            quantity_sold=Sum("quantity"),
            sales_value=Sum(_line_total_expression()),
        )
        .order_by("crop__crop_name", "unit")
    )
    for row in crop_rows:
        row["share_percent"] = (
            row["sales_value"] * Decimal("100") / sales_total
            if sales_total
            else ZERO
        )

    sales_by_month = {
        row["month"]: row["total"] or ZERO
        for row in sales_items.annotate(month=TruncMonth("order__order_date"))
        .values("month")
        .annotate(total=Sum(_line_total_expression()))
    }

    months = _month_starts(period.start, period.end)
    payments_by_month = {}
    collection_total = None
    payment_count = None
    current_outstanding = None
    historical_outstanding = None
    overdue_outstanding = None
    if include_payments:
        payments = Payment.objects.filter(
            payment_date__range=(period.start, period.end),
        )
        collection_aggregate = payments.aggregate(
            total=Sum("amount_paid"),
            count=Count("pk"),
        )
        collection_total = collection_aggregate["total"] or ZERO
        payment_count = collection_aggregate["count"]
        payments_by_month = {
            row["month"]: row["total"] or ZERO
            for row in payments.annotate(month=TruncMonth("payment_date"))
            .values("month")
            .annotate(total=Sum("amount_paid"))
        }

        current_balances = Order.objects.with_outstanding_balance().filter(
            order_date__range=(period.start, period.end),
        )
        current_outstanding = (
            current_balances.aggregate(total=Sum("annotated_balance"))["total"] or ZERO
        )

        as_of = Order.objects.with_outstanding_balance_as_of(period.end).filter(
            order_date__lte=period.end,
        )
        historical_outstanding = (
            as_of.aggregate(total=Sum("annotated_balance"))["total"] or ZERO
        )
        overdue_outstanding = (
            as_of.filter(payment_due_date__lt=period.end)
            .aggregate(total=Sum("annotated_balance"))["total"]
            or ZERO
        )

    monthly_trend = [
        {
            "month": month,
            "sales": sales_by_month.get(month, ZERO),
            "collections": payments_by_month.get(month, ZERO),
        }
        for month in months
    ]
    return SalesReport(
        period=period,
        total_sales=sales_total,
        order_count=order_count,
        average_order_value=average,
        crop_breakdown=crop_rows,
        monthly_trend=monthly_trend,
        has_sales=bool(order_count),
        collections_total=collection_total,
        payment_count=payment_count,
        current_period_outstanding=current_outstanding,
        outstanding_as_of_end=historical_outstanding,
        overdue_as_of_end=overdue_outstanding,
        has_collections=bool(collection_total),
    )
