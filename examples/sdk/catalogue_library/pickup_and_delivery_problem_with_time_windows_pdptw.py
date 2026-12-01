"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "pickup-and-delivery-problem-with-time-windows-pdptw",
    "decision_variables": ["route[v]", "arrival[i]", "load[v,k]"],
    "objective": "Lexicographically minimize fleet use then travel under declared feasibility priorities",
    "hard_rules_to_encode": [
        "Visit each event once",
        "Serve paired events on one vehicle with pickup first",
        "Respect windows and load bounds along the route",
    ],
    "input_fields_to_map": "paired pickup/delivery IDs, signed demands, service times, travel matrix and windows",
    "candidate_definition": "One paired-request-feasible route with timing and cumulative load",
    "semantic_check": "A single sum of route demands can be zero while the peak in-route load exceeds capacity.",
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
