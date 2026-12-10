"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "vehicle-routing-problem-with-transshipment-facilities-vrptf",
    "decision_variables": ["serve_via[i] ∈ direct ∪ facilities", "route[v]"],
    "objective": "min vehicle distance plus customer-facility assignment cost",
    "hard_rules_to_encode": [
        "Serve each customer once by one allowed mode",
        "Account for transferred demand in vehicle load",
        "Respect capacities and depot return",
    ],
    "input_fields_to_map": "customer demand, transfer facilities, assignment distances/costs and vehicle data",
    "candidate_definition": "A route plus the customers it serves through each visited facility",
    "semantic_check": "Counting only vehicle travel omits the transshipment assignment part of the objective.",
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
