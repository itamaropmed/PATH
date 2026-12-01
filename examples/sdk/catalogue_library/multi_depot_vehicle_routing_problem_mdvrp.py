"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "multi-depot-vehicle-routing-problem-mdvrp",
    "decision_variables": ["depot[v]", "route[v]: customer order"],
    "objective": "min total travel distance",
    "hard_rules_to_encode": [
        "Serve customers once",
        "Preserve each vehicle's depot",
        "Respect depot fleet bounds, vehicle capacity and route duration",
    ],
    "input_fields_to_map": "depot coordinates/fleets, customer demands/service times, travel costs and duration limits",
    "candidate_definition": "A complete route tagged with its depot",
    "semantic_check": "This variant chooses vehicle/customer assignments among existing depots; it does not automatically optimize depot opening.",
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
