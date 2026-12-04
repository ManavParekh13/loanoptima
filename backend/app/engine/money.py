"""Decimal helpers shared by the calculation engine.

Policy (see docs/calculation-engine.md):
  * All authoritative arithmetic uses ``decimal.Decimal`` inside ``ENGINE_CONTEXT``
    (34 significant digits), never binary floating point.
  * Intermediate values are carried at full precision.
  * A single rounding policy - ROUND_HALF_UP to 2 decimal places - is applied
    only when values leave the engine (``to_money``).
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Context, Decimal, InvalidOperation

ENGINE_CONTEXT = Context(prec=34, rounding=ROUND_HALF_EVEN)

ZERO = Decimal(0)
ONE = Decimal(1)
HUNDRED = Decimal(100)
TWELVE = Decimal(12)
CENT = Decimal("0.01")
# Residual below which a balance is treated as fully repaid (a tenth of a paisa).
SETTLEMENT_TOLERANCE = Decimal("0.001")


def D(value: object) -> Decimal:
    """Convert ints, strings and Decimals to Decimal.

    Floats are converted through ``str`` so that ``D(8.5) == Decimal("8.5")``
    rather than the binary expansion of 8.5's nearest double.
    """
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise TypeError("booleans are not numeric loan inputs")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, str):
        try:
            return Decimal(value.strip())
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {value!r}") from exc
    raise TypeError(f"unsupported numeric type: {type(value).__name__}")


def to_money(value: Decimal) -> Decimal:
    """The engine's single output rounding rule: ROUND_HALF_UP to 2 dp."""
    rounded = value.quantize(CENT, rounding=ROUND_HALF_UP)
    # Normalise negative zero produced by tiny negative residuals.
    return rounded if rounded != ZERO else ZERO.quantize(CENT)


def to_rate(value: Decimal, places: int = 4) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
