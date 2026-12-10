"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "revenue-management-problem",
    "decision_variables": ["initial_stock ≥ 0", "sales_policy[t] or booking_limit[t]"],
    "objective": "max simulated expected net revenue",
    "hard_rules_to_encode": [
        "Do not sell more stock than available",
        "Honor realized demand and policy rules",
        "Evaluate decisions without future-demand clairvoyance",
    ],
    "input_fields_to_map": "purchase cost, period prices, demand distributions, horizon and simulation seeds",
    "candidate_definition": "One inventory-and-sales policy evaluated across scenarios",
    "semantic_check": "A policy may depend on observed history, not unseen future random demand. Keep random seeds and evaluation budgets explicit.",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--describe", action="store_true")
    parser.add_argument("--input", help="Reserved for a future exact domain reader")
    parser.add_argument("--seconds", type=float, default=2)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--alpha", type=int)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    if args.describe:
        print(json.dumps({"status": "modeling_blueprint", "formulation": FORMULATION}, indent=2))
        return 0
    print(
        json.dumps(
            {
                "status": "not_implemented",
                "template_id": FORMULATION["template_id"],
                "reason": "An exact adapter, generator, selector encoding and independent validator are required.",
            }
        )
    )
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
