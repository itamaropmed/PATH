"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "dial-a-ride-problem-darp",
    "decision_variables": ["route[v]: ordered pickup/dropoff events", "arrival[e] ≥ 0"],
    "objective": "min lateness and travel using declared priority",
    "hard_rules_to_encode": [
        "Pickup precedes its paired dropoff in one vehicle",
        "Load remains within capacity",
        "Respect ride-time limits and declared window policy",
    ],
    "input_fields_to_map": "paired requests, time windows, service times, capacity, maximum ride times",
    "candidate_definition": "One passenger-feasible vehicle route including its schedule",
    "semantic_check": "Record whether time windows are hard or priced lateness; a simple delivery route is not equivalent.",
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
