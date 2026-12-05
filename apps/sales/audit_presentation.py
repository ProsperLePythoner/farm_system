"""Human-readable presentation helpers for financial audit snapshots."""

from decimal import Decimal, InvalidOperation

from django.utils.dateparse import parse_date
from django.utils.formats import date_format


FIELD_LABELS = {
    "amount_paid": "Amount paid",
    "customer_name": "Customer",
    "line_total": "Line total",
    "notes": "Notes",
    "order_date": "Order date",
    "payment_date": "Payment date",
    "payment_due_date": "Payment due date",
    "quantity": "Quantity",
    "total_amount": "Total amount",
    "unit": "Unit",
    "unit_price": "Unit price",
}

ITEM_FIELDS = ("crop_name", "quantity", "unit_price", "line_total")


def _label(key):
    return FIELD_LABELS.get(key, key.replace("_", " ").strip().capitalize())


def _is_internal_identifier(key):
    return key == "id" or key.endswith("_id") or key.endswith("_identifier")


def _decimal(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _format_number(value, decimals=2, trim_zeros=False):
    number = _decimal(value)
    if number is None:
        return str(value)
    formatted = f"{number:,.{decimals}f}"
    if trim_zeros:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted


def _format_value(key, value, siblings=None):
    if value is None:
        return "Not set"
    if value == "":
        return "Empty"
    if key.endswith("_date") or key in {"date", "order_date", "payment_date"}:
        try:
            parsed = parse_date(str(value))
        except ValueError:
            parsed = None
        if parsed:
            return date_format(parsed, "j F Y")
    if key in {"amount_paid", "line_total", "total_amount", "unit_price"}:
        number = _decimal(value)
        if number is not None:
            return f"TSh {number:,.2f}"
    if key == "quantity" or key.endswith("_quantity"):
        quantity = _format_number(value, trim_zeros=True)
        if quantity in {"Not recorded", "Not set"}:
            return quantity
        unit = (siblings or {}).get("unit")
        return f"{quantity} {unit}".strip() if unit else quantity
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (dict, list, tuple)):
        return _format_nested_value(value)
    return str(value)


def _format_nested_value(value):
    if isinstance(value, dict):
        parts = [
            f"{_label(key)}: {_format_value(key, item, value)}"
            for key, item in value.items()
            if not _is_internal_identifier(key)
        ]
        return "; ".join(parts) if parts else "No details recorded"
    if isinstance(value, (list, tuple)):
        return ", ".join(_format_nested_value(item) for item in value) if value else "Empty"
    return str(value) if value is not None else "Not set"


def _flatten_fields(values, prefix=""):
    fields = []
    has_quantity = any(key == "quantity" or key.endswith("_quantity") for key in values)
    for key, value in values.items():
        if _is_internal_identifier(key) or (key == "unit" and has_quantity):
            continue
        label = f"{prefix} — {_label(key)}" if prefix else _label(key)
        if isinstance(value, dict):
            if value:
                fields.extend(_flatten_fields(value, label))
            else:
                fields.append({"label": label, "value": "Empty"})
        elif isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
            for index, item in enumerate(value, start=1):
                fields.extend(_flatten_fields(item, f"{label} {index}"))
        else:
            fields.append({
                "label": label,
                "value": _format_value(key, value, values),
            })
    return fields


def _present_items(items):
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return {
            "rows": [],
            "empty": True,
            "fallback": _format_nested_value(items),
        }

    rows = []
    for item in items:
        if not isinstance(item, dict):
            rows.append({
                "crop": _format_value("crop_name", item),
                "quantity": "Not recorded",
                "unit_price": "Not recorded",
                "line_total": "Not recorded",
                "extra_fields": [],
            })
            continue
        quantity = _format_value(
            "quantity",
            item.get("quantity", "Not recorded"),
            item,
        )
        rows.append({
            "crop": _format_value("crop_name", item.get("crop_name", "Not recorded")),
            "quantity": quantity,
            "unit_price": _format_value(
                "unit_price",
                item.get("unit_price", "Not recorded"),
            ),
            "line_total": _format_value(
                "line_total",
                item.get("line_total", "Not recorded"),
            ),
            "extra_fields": _flatten_fields({
                key: value
                for key, value in item.items()
                if key not in {*ITEM_FIELDS, "unit"} and not _is_internal_identifier(key)
            }),
        })
    return {"rows": rows, "empty": not rows, "fallback": ""}


def present_audit_values(values, record_type=None):
    """Return display-ready fields while distinguishing absent from empty data."""
    heading = {
        "order": "Order details",
        "payment": "Payment details",
    }.get(record_type, "Recorded details")
    if values is None:
        return {
            "state": "unrecorded",
            "heading": heading,
            "fields": [],
            "items": None,
        }
    if not isinstance(values, dict):
        return {
            "state": "values",
            "heading": heading,
            "fields": [{"label": "Value", "value": _format_value("value", values)}],
            "items": None,
        }
    if not values:
        return {"state": "empty", "heading": heading, "fields": [], "items": None}

    items = _present_items(values["items"]) if "items" in values else None
    fields = _flatten_fields({
        key: value for key, value in values.items() if key != "items"
    })
    return {
        "state": "values",
        "heading": heading,
        "fields": fields,
        "items": items,
    }
