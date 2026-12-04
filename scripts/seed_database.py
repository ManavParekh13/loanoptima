"""Seed a running stack with a demo user and sample loans.

    python scripts/seed_database.py --base-url http://localhost:8000 [--email demo@example.com]

The password is generated randomly and printed once - nothing is hard-coded.
Loans are illustrative examples typed in by hand, not real borrower data.
"""

from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _client import Client  # noqa: E402

SAMPLE_LOANS = [
    {"name": "Home loan", "loan_type": "home", "principal": 5000000, "annual_interest_rate": 8.5,
     "tenure_months": 240, "start_date": "2024-04-10", "outstanding_principal": 4720000, "remaining_months": 212,
     "property_value": 8500000},
    {"name": "Car loan", "loan_type": "vehicle", "principal": 900000, "annual_interest_rate": 9.75,
     "tenure_months": 60, "start_date": "2025-01-05", "outstanding_principal": 690000, "remaining_months": 37,
     "prepayment_penalty_percent": 2},
    {"name": "Personal loan", "loan_type": "personal", "principal": 300000, "annual_interest_rate": 13.5,
     "tenure_months": 36, "start_date": "2026-06-01"},
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--email", default=f"demo-{secrets.token_hex(3)}@example.com")
    args = ap.parse_args()
    c = Client(args.base_url)
    password = secrets.token_urlsafe(12) + "7q"
    c.token = c.call("POST", "/auth/register", {"email": args.email, "password": password}, 201)["access_token"]
    for loan in SAMPLE_LOANS:
        created = c.call("POST", "/loans", loan, 201)
        c.call("POST", f"/loans/{created['id']}/scenarios",
               {"scenario_type": "monthly_prepayment", "parameters": {"amount": 5000}}, 201)
        print(f"created {created['name']}: EMI {created['summary']['emi']}")
    print(f"\nDemo login -> email: {args.email}  password: {password}")


if __name__ == "__main__":
    main()
