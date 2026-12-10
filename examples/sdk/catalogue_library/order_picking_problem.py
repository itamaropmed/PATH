"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "order-picking-problem",
    "decision_variables": ["π: pick-location permutation"],
    "objective": "min total warehouse-route length",
    "hard_rules_to_encode": [
        "Visit every required pick",
        "Travel along legal aisles and cross aisles",
        "Return to the depot",
    ],
    "input_fields_to_map": "pick coordinates, aisle layout, depot and warehouse distance policy",
    "candidate_definition": "A legal complete picker route or aisle-aware segment",
    "semantic_check": "Straight-line distance may cross shelving and underestimate the real warehouse path.",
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
