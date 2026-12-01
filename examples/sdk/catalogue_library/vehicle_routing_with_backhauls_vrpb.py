"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "vehicle-routing-with-backhauls-vrpb",
    "decision_variables": ["route[v]", "load[v,k] ≥ 0"],
    "objective": "Declared fleet-first then travel-distance objectives",
    "hard_rules_to_encode": [
        "Serve each customer once",
        "Visit linehaul deliveries before backhaul pickups",
        "Respect load throughout the tour",
    ],
    "input_fields_to_map": "delivery/pickup customer classes, quantities, depot, capacity and distances",
    "candidate_definition": "A route with explicit delivery-to-pickup transition",
    "semantic_check": "Do not mix pickup visits into the linehaul prefix just because total demand appears feasible.",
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
