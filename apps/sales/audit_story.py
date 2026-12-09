"""Turn raw financial audit snapshots into plain-language stories for people.

The audit log stores machine snapshots (JSON). This module is the only place
that knows how to read them back as "who did what, and what it did to the
money", so the audit page never shows keys, ids or raw data structures.

Every function tolerates missing, empty or legacy values: an old row with odd
data must still render as readable text rather than break the page.
"""

from decimal import Decimal, InvalidOperation

from django.urls import reverse
from django.utils.dateparse import parse_date
from django.utils.formats import date_format

from .models import FinancialAuditLog

MONEY_KEYS = {"amount_paid", "line_total", "total_amount", "unit_price"}
LABELS = {
    "amount_paid": "Amount paid",
    "customer_name": "Customer",
    "line_total": "Line total",
    "notes": "Notes",
    "order_date": "Order date",
    "payment_date": "Payment date",
    "payment_due_date": "Payment due date",
    "quantity": "Quantity",
    "total_amount": "Order total",
    "unit": "Unit",
    "unit_price": "Unit price",
}
# Known fields are listed first, in this order; anything else follows.
FIELD_ORDER = (
    "customer_name",
    "order_date",
    "payment_due_date",
    "total_amount",
    "amount_paid",
    "payment_date",
)
FACT_KEYS = {
    FinancialAuditLog.RECORD_ORDER: ("order_date", "payment_due_date", "total_amount"),
    FinancialAuditLog.RECORD_PAYMENT: ("amount_paid", "payment_date"),
}
KINDS = {
    FinancialAuditLog.ACTION_CREATED: ("added", "Added", "+"),
    FinancialAuditLog.ACTION_UPDATED: ("changed", "Changed", "~"),
    FinancialAuditLog.ACTION_DELETED: ("removed", "Removed", "\u2212"),
}
ARROW = "\u2192"


# --------------------------------------------------------------------------
# Small formatting helpers
# --------------------------------------------------------------------------

def _dec(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def money(value):
    """'TSh 1,000,000' for whole shillings, 'TSh 62.50' for older odd amounts."""
    number = _dec(value)
    if number is None:
        return "Not recorded" if value in (None, "") else str(value)
    body = (
        f"{abs(number):,.0f}"
        if number == number.to_integral_value()
        else f"{abs(number):,.2f}"
    )
    return f"{'-' if number < 0 else ''}TSh {body}"


def signed_money(delta):
    sign = "+" if delta > 0 else "\u2212"
    return f"{sign}{money(abs(delta))}"


def quantity(value, unit=""):
    number = _dec(value)
    if number is None:
        return "Not recorded"
    text = f"{number:,.2f}".rstrip("0").rstrip(".")
    return f"{text} {unit}".strip() if unit else text


def date_text(value):
    try:
        parsed = parse_date(str(value))
    except ValueError:
        parsed = None
    return date_format(parsed, "j F Y") if parsed else str(value)


def _is_internal(key):
    return key == "id" or key.endswith("_id") or key.endswith("_identifier")


def _label(key):
    return LABELS.get(key, key.replace("_", " ").strip().capitalize())


def value_text(key, value):
    if value is None or value == "":
        return "Not set"
    if key in MONEY_KEYS:
        return money(value)
    if key.endswith("_date"):
        return date_text(value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dict):
        parts = [
            f"{_label(k)}: {value_text(k, v)}"
            for k, v in value.items()
            if not _is_internal(k)
        ]
        return "; ".join(parts) or "Not set"
    if isinstance(value, (list, tuple)):
        return ", ".join(value_text(key, v) for v in value) or "Not set"
    return str(value)


def _snapshot(values):
    return values if isinstance(values, dict) else {}


def _sort_key(key):
    return (FIELD_ORDER.index(key) if key in FIELD_ORDER else len(FIELD_ORDER), key)


# --------------------------------------------------------------------------
# Items (order lines)
# --------------------------------------------------------------------------

def _item_list(value):
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _item_summary(item):
    unit_price = item.get("unit_price")
    line_total = item.get("line_total")
    parts = [quantity(item.get("quantity"), item.get("unit", ""))]
    if unit_price is not None:
        parts.append(f"at {money(unit_price)}")
    text = " ".join(parts)
    if line_total is not None:
        text += f" = {money(line_total)}"
    return text


def _item_rows(items):
    return [
        {
            "crop": item.get("crop_name") or "Unknown crop",
            "quantity": quantity(item.get("quantity"), item.get("unit", "")),
            "unit_price": money(item.get("unit_price")),
            "line_total": money(item.get("line_total")),
        }
        for item in _item_list(items)
    ]


def _item_changes(previous_items, new_items):
    before, after = _item_list(previous_items), _item_list(new_items)
    status_labels = {"added": "Added", "removed": "Removed", "changed": "Changed"}
    rows = []

    if any("id" not in item for item in before + after):
        # Legacy rows without line ids cannot be matched up: show both sides.
        pairs = [("removed", i) for i in before] + [("added", i) for i in after]
        for status, item in pairs:
            rows.append((status, item.get("crop_name") or "Unknown crop", _item_summary(item)))
    else:
        old = {item["id"]: item for item in before}
        new = {item["id"]: item for item in after}
        for item_id, item in old.items():
            if item_id not in new:
                rows.append(("removed", item.get("crop_name") or "Unknown crop", _item_summary(item)))
        for item_id, item in new.items():
            if item_id not in old:
                rows.append(("added", item.get("crop_name") or "Unknown crop", _item_summary(item)))
        for item_id, item in new.items():
            if item_id not in old:
                continue
            was = old[item_id]
            bits = []
            if was.get("crop_name") != item.get("crop_name"):
                bits.append(f"Crop: {was.get('crop_name')} {ARROW} {item.get('crop_name')}")
            if (was.get("quantity"), was.get("unit")) != (item.get("quantity"), item.get("unit")):
                bits.append(
                    f"Quantity: {quantity(was.get('quantity'), was.get('unit', ''))} "
                    f"{ARROW} {quantity(item.get('quantity'), item.get('unit', ''))}"
                )
            if was.get("unit_price") != item.get("unit_price"):
                bits.append(
                    f"Unit price: {money(was.get('unit_price'))} "
                    f"{ARROW} {money(item.get('unit_price'))}"
                )
            if was.get("line_total") != item.get("line_total"):
                bits.append(
                    f"Line total: {money(was.get('line_total'))} "
                    f"{ARROW} {money(item.get('line_total'))}"
                )
            if bits:
                rows.append(("changed", item.get("crop_name") or "Unknown crop", "; ".join(bits)))

    return [
        {"status": status, "status_label": status_labels[status], "crop": crop, "detail": detail}
        for status, crop, detail in rows
    ]


# --------------------------------------------------------------------------
# The story
# --------------------------------------------------------------------------

def _customer_name(entry, *snapshots):
    for snapshot in snapshots:
        if snapshot.get("customer_name"):
            return snapshot["customer_name"]
    if entry.customer_id:
        return entry.customer.customer_name
    if entry.customer_identifier:
        return f"customer #{entry.customer_identifier} (deleted)"
    return ""


def _money_chip(entry, previous, new):
    """The one number that matters for this event, with a direction."""
    is_payment = entry.record_type == FinancialAuditLog.RECORD_PAYMENT
    action = entry.action
    if is_payment:
        if action == FinancialAuditLog.ACTION_CREATED and _dec(new.get("amount_paid")) is not None:
            return {"tone": "in", "text": f"{money(new['amount_paid'])} received"}
        if action == FinancialAuditLog.ACTION_DELETED and _dec(previous.get("amount_paid")) is not None:
            return {"tone": "out", "text": f"{money(previous['amount_paid'])} taken off"}
        before, after = _dec(previous.get("amount_paid")), _dec(new.get("amount_paid"))
        if action == FinancialAuditLog.ACTION_UPDATED and before is not None and after is not None:
            delta = after - before
            if delta:
                return {
                    "tone": "in" if delta > 0 else "out",
                    "text": f"{signed_money(delta)} received",
                }
        return None

    if action == FinancialAuditLog.ACTION_CREATED and _dec(new.get("total_amount")) is not None:
        return {"tone": "neutral", "text": f"Order total {money(new['total_amount'])}"}
    if action == FinancialAuditLog.ACTION_DELETED and _dec(previous.get("total_amount")) is not None:
        return {"tone": "neutral", "text": f"Order total {money(previous['total_amount'])} removed"}
    before, after = _dec(previous.get("total_amount")), _dec(new.get("total_amount"))
    if action == FinancialAuditLog.ACTION_UPDATED and before is not None and after is not None:
        delta = after - before
        if delta:
            return {"tone": "neutral", "text": f"Order total {signed_money(delta)}"}
    return None


def _headline(entry, previous, new, customer):
    order_ref = f"order #{entry.order_identifier or entry.record_identifier}"
    who = f" for {customer}" if customer else ""
    action = entry.action
    if entry.record_type == FinancialAuditLog.RECORD_ORDER:
        verb = {
            FinancialAuditLog.ACTION_CREATED: "created",
            FinancialAuditLog.ACTION_UPDATED: "edited",
            FinancialAuditLog.ACTION_DELETED: "deleted",
        }.get(action, "changed")
        return f"{verb} order #{entry.record_identifier}{who}"

    if action == FinancialAuditLog.ACTION_CREATED:
        amount = f" of {money(new['amount_paid'])}" if _dec(new.get("amount_paid")) is not None else ""
        return f"recorded a payment{amount} on {order_ref}{who}"
    if action == FinancialAuditLog.ACTION_DELETED:
        amount = f" of {money(previous['amount_paid'])}" if _dec(previous.get("amount_paid")) is not None else ""
        return f"removed a payment{amount} from {order_ref}{who}"
    return f"corrected a payment on {order_ref}{who}"


def build_audit_story(entry):
    """Describe one audit entry for display. Never raises on odd stored data."""
    previous = _snapshot(entry.previous_values)
    new = _snapshot(entry.new_values)
    kind, kind_label, marker = KINDS.get(entry.action, ("changed", "Changed", "~"))
    is_order = entry.record_type == FinancialAuditLog.RECORD_ORDER
    customer = _customer_name(entry, new, previous)

    story = {
        "kind": kind,
        "kind_label": kind_label,
        "marker": marker,
        "type_label": "Order" if is_order else "Payment",
        "actor": entry.actor_username or "Someone",
        "headline": _headline(entry, previous, new, customer),
        "money": _money_chip(entry, previous, new),
        "changes": [],
        "facts": [],
        "item_rows": [],
        "item_changes": [],
        "order_url": (
            reverse("sales:order-detail", args=[entry.order_id]) if entry.order_id else None
        ),
        "order_label": f"Order #{entry.order_identifier}" if entry.order_identifier else "",
    }

    if entry.action == FinancialAuditLog.ACTION_UPDATED:
        keys = sorted(
            (
                key for key in previous.keys() | new.keys()
                if key != "items" and not _is_internal(key)
            ),
            key=_sort_key,
        )
        story["changes"] = [
            {
                "label": _label(key),
                "before": value_text(key, previous.get(key)),
                "after": value_text(key, new.get(key)),
            }
            for key in keys
        ]
        if "items" in previous or "items" in new:
            story["item_changes"] = _item_changes(previous.get("items"), new.get("items"))
        return story

    snapshot = new if entry.action == FinancialAuditLog.ACTION_CREATED else previous
    wanted = FACT_KEYS[entry.record_type] if entry.record_type in FACT_KEYS else ()
    known = set(wanted) | {"items", "customer_name"}
    keys = [key for key in wanted if key in snapshot] + sorted(
        key for key in snapshot if key not in known and not _is_internal(key)
    )
    story["facts"] = [
        {"label": _label(key), "value": value_text(key, snapshot[key])} for key in keys
    ]
    if "items" in snapshot:
        story["item_rows"] = _item_rows(snapshot["items"])
    return story
