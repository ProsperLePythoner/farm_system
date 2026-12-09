"""Focused audit snapshots for sales orders and payments."""

import logging
from decimal import Decimal

from .models import FinancialAuditLog

logger = logging.getLogger(__name__)


def order_audit_snapshot(order):
    # Items are read fresh and the total is derived from them, so the snapshot
    # can never disagree with its own item rows (a prefetched ``order.items``
    # cache would otherwise still hold the pre-edit values).
    items = list(order.items.select_related("crop").order_by("pk"))
    total = sum((item.line_total for item in items), Decimal("0.00"))
    return {
        "customer_id": order.customer_id,
        "customer_name": order.customer.customer_name,
        "order_date": order.order_date.isoformat(),
        "payment_due_date": (
            order.payment_due_date.isoformat() if order.payment_due_date else None
        ),
        "total_amount": str(total),
        "items": [
            {
                "id": item.pk,
                "crop_id": item.crop_id,
                "crop_name": item.crop.crop_name,
                "harvest_id": item.harvest_id,
                "quantity": str(item.quantity),
                "unit": item.unit,
                "unit_price": str(item.unit_price),
                "line_total": str(item.line_total),
            }
            for item in items
        ],
    }


def payment_audit_snapshot(payment):
    return {
        "amount_paid": str(payment.amount_paid),
        "payment_date": payment.payment_date.isoformat(),
    }


def record_financial_audit(
    *,
    user,
    action,
    record_type,
    record_identifier,
    description,
    previous_values=None,
    new_values=None,
    customer=None,
    order=None,
):
    previous_values = previous_values or {}
    new_values = new_values or {}
    if action == FinancialAuditLog.ACTION_UPDATED:
        changed_keys = {
            key
            for key in previous_values.keys() | new_values.keys()
            if previous_values.get(key) != new_values.get(key)
        }
        previous_values = {
            key: previous_values.get(key)
            for key in changed_keys
        }
        new_values = {
            key: new_values.get(key)
            for key in changed_keys
        }

    audit_entry = FinancialAuditLog.objects.create(
        actor=user,
        actor_username=user.get_username(),
        action=action,
        record_type=record_type,
        record_identifier=str(record_identifier),
        customer=customer,
        customer_identifier=str(customer.pk) if customer else "",
        order=order,
        order_identifier=str(order.pk) if order else "",
        previous_values=previous_values,
        new_values=new_values,
        description=description,
    )
    return audit_entry
