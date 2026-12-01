"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "job-shop-scheduling-problem-with-intensity",
    "decision_variables": ["start[o], finish[o] ≥ 0", "order[m]"],
    "objective": "min Cmax",
    "hard_rules_to_encode": [
        "Accumulate sufficient processing work from intensity over time",
        "Respect operation precedence",
        "Prevent machine overlap",
    ],
    "input_fields_to_map": "operation work requirements and machine intensity calendars",
    "candidate_definition": "A job or machine schedule with intensity-aware completion times",
    "semantic_check": "Fixed wall-clock duration cannot replace integrated processing intensity.",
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
