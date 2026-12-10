"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "multi-trip-capacitated-vehicle-routing-problem-mtcvrp",
    "decision_variables": ["route[v]: customers and unloading depots", "load[v,k] ≥ 0"],
    "objective": "min total travel distance",
    "hard_rules_to_encode": [
        "Serve each customer with one vehicle",
        "Reset load only at legal unloading depots",
        "Respect load and maximum-distance limits",
    ],
    "input_fields_to_map": "customers, pickup demands, unloading depots, capacity, travel limits",
    "candidate_definition": "One vehicle's complete multi-trip route with unload events",
    "semantic_check": "Splitting a vehicle into independent unlimited routes would lose its shared distance and identity limits.",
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
