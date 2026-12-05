"""The definition of a "worthwhile" refinance, shared by training and serving.

refinance_worthwhile = 1 when the deterministic net saving is at least
max(25,000, 1% of the outstanding principal) - i.e. *meaningful*, not merely
positive.
"""

from __future__ import annotations

from decimal import Decimal

MIN_SAVING = Decimal(25_000)
MIN_SAVING_FRACTION = Decimal("0.01")


def label_rule(net_savings: Decimal, outstanding: Decimal) -> int:
    return int(net_savings >= max(MIN_SAVING, outstanding * MIN_SAVING_FRACTION))


LABEL_RULE_TEXT = "net_savings >= max(25000, 1% of outstanding_principal)"
