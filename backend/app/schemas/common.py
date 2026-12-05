from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import PlainSerializer

# Money leaves the API as a JSON number already rounded to 2 dp by the engine
# (ROUND_HALF_UP). The float conversion is transport-only: the shortest repr of
# a 2-dp Decimal round-trips exactly as text.
Money = Annotated[Decimal, PlainSerializer(lambda v: float(v), return_type=float, when_used="json")]
Rate = Annotated[Decimal, PlainSerializer(lambda v: float(v), return_type=float, when_used="json")]

DISCLAIMER = (
    "LoanOptima provides mathematical simulations and analytical estimates for informational purposes. "
    "It does not provide financial advice or guarantee that refinancing or any repayment strategy will be "
    "beneficial. Actual loan terms, fees, taxes, lender policies, and market conditions may affect the outcome."
)
