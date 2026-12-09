"""Single home for the Tanzanian shilling rules used by every financial record.

The smallest payable amount in TSh liquid currency is 50, so:

* every line total is rounded to a whole shilling (never fractions of a cent),
* a unit price and a payment must be at least ``MIN_AMOUNT``,
* a payment may be below ``MIN_AMOUNT`` only when it clears the final
  remainder of an order (otherwise a balance of, say, TSh 30 could never be
  settled).
"""

from decimal import Decimal, ROUND_HALF_UP

MIN_AMOUNT = Decimal("50")
WHOLE_SHILLING = Decimal("1")

MIN_AMOUNT_MESSAGE = "The minimum amount is TSh 50."


def round_tsh(value) -> Decimal:
    """Round to a whole shilling, halves going up (matches the database ROUND)."""
    return Decimal(value).quantize(WHOLE_SHILLING, rounding=ROUND_HALF_UP)


def is_whole_shilling(value) -> bool:
    return Decimal(value) == Decimal(value).to_integral_value()
