"""Money helpers. All amounts are integer paise – never floats."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

PAISE_PER_RUPEE = 100


def rupees_to_paise(value: int | str | Decimal) -> int:
    """Convert rupees (int, numeric string or Decimal) to paise, rounding half up.

    Floats are rejected on purpose: 0.1 + 0.2 style errors must never reach the ledger.
    """
    if isinstance(value, float):
        raise TypeError("Use int, str or Decimal for money, not float")
    try:
        amount = Decimal(str(value).replace(",", "").replace("₹", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"Not a valid rupee amount: {value!r}") from exc
    if amount < 0:
        raise ValueError("Money amounts cannot be negative")
    return int((amount * PAISE_PER_RUPEE).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def format_inr(paise: int) -> str:
    """Format paise as Indian rupees with lakh/crore grouping, e.g. 1234567 -> '₹12,345.67'."""
    if paise < 0:
        return "-" + format_inr(-paise)
    rupees, rem = divmod(paise, PAISE_PER_RUPEE)
    digits = str(rupees)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"₹{digits}" if rem == 0 else f"₹{digits}.{rem:02d}"
