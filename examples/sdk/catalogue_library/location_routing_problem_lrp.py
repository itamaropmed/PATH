"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "location-routing-problem-lrp",
    "decision_variables": ["open[d] ∈ {0,1}", "depot[v]", "route[v]"],
    "objective": "min route distance plus depot and route opening costs",
    "hard_rules_to_encode": [
        "Serve each customer once",
        "Each route returns to its chosen depot",
        "Respect vehicle and aggregate depot capacities",
    ],
    "input_fields_to_map": "candidate depots, opening costs, capacities, customer demands and distances",
    "candidate_definition": "A depot-based route with a shared depot-activation contribution",
    "semantic_check": "Depot opening costs are charged once globally, not once per generated route.",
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
