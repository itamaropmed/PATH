"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "split-delivery-vehicle-routing-sdvrp",
    "decision_variables": ["route[v]", "quantity[v,i] ≥ 0"],
    "objective": "min total travel distance",
    "hard_rules_to_encode": [
        "Deliver at least each customer's demand",
        "Respect every vehicle's capacity",
        "Link positive deliveries to visits and depot-return routes",
    ],
    "input_fields_to_map": "customer demands, travel costs, vehicle capacities and fleet",
    "candidate_definition": "A route with explicit per-customer delivered quantities",
    "semantic_check": "A standard exact-one-visit coverage rule is wrong here because deliveries may be split.",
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
