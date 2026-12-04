"""End-to-end smoke test of a running stack (spec section 15 user flow).

    python scripts/smoke_test.py --base-url http://localhost:8080
"""

from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _client import Client  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8080")
    args = ap.parse_args()
    c = Client(args.base_url)

    assert c.call("GET", "/health") == {"status": "healthy"}
    email = f"smoke-{secrets.token_hex(5)}@example.com"
    password = secrets.token_urlsafe(14) + "9z"
    c.token = c.call("POST", "/auth/register", {"email": email, "password": password}, 201)["access_token"]
    print("registered", email)

    loan = c.call("POST", "/loans", {"name": "₹50L home loan", "principal": 5000000, "annual_interest_rate": 8.5,
                                     "tenure_months": 240, "start_date": "2026-12-05", "loan_type": "home"}, 201)
    lid = loan["id"]
    calc = c.call("POST", f"/loans/{lid}/calculate")
    assert calc["metrics"]["emi"] == 43391.16, calc
    print("baseline EMI", calc["metrics"]["emi"], "total interest", calc["metrics"]["total_interest"])

    sched = c.call("GET", f"/loans/{lid}/amortization")
    assert len(sched["entries"]) == 240 and sched["entries"][-1]["closing_balance"] == 0

    for kind, params in [("monthly_prepayment", {"amount": 10000}), ("emi_increase", {"percent": 10})]:
        s = c.call("POST", f"/loans/{lid}/scenarios", {"scenario_type": kind, "parameters": params}, 201)
        print(f"scenario {kind}: interest saved {s['comparison']['interest_saved']}, "
              f"{s['comparison']['tenure_reduction']} months sooner")

    opt = c.call("POST", f"/loans/{lid}/optimize", {"monthly_budget": 10000, "lump_sum_available": 200000,
                                                     "market_rate": 7.6})
    print("recommended:", opt["recommended"]["name"], "| net savings", opt["recommended"]["comparison"]["net_savings"])

    ref = c.call("POST", f"/loans/{lid}/refinancing-analysis", {"market_rate": 7.6, "fixed_fees": 10000})
    ml = ref["ml"]
    print("refinance net savings", ref["net_savings"], "| worthwhile", ref["worthwhile"],
          "| ML", ml.get("opportunity_level"), ml.get("opportunity_score"), ml.get("training_data"))
    assert ml["available"], "ML model should be loaded in the container"

    # ownership isolation
    other = Client(args.base_url)
    other.token = other.call("POST", "/auth/register", {"email": f"o-{secrets.token_hex(5)}@example.com",
                                                        "password": secrets.token_urlsafe(14) + "9z"}, 201)["access_token"]
    other.call("GET", f"/loans/{lid}", expect=403)
    c.call("DELETE", f"/loans/{lid}", expect=204)
    print("smoke test passed")


if __name__ == "__main__":
    main()
