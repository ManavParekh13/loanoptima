"""Indian-style currency formatting for human-readable messages (₹12,34,567).

The API's numeric fields stay plain numbers; this is only for prose such as
recommendations, so the text matches what the UI shows next to it.
"""

from decimal import ROUND_HALF_UP, Decimal


def format_inr(amount: Decimal | int | float) -> str:
    value = Decimal(str(amount)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    sign = "-" if value < 0 else ""
    digits = str(abs(value))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join([*groups, tail])
    return f"{sign}₹{digits}"
