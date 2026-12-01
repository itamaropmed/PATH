"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "capacitated-vehicle-routing-problem-with-time-windows-and-regular-breaks",
    "decision_variables": ["route[v]: customer sequence", "arrival[i] ≥ 0", "break_start[v,k] ≥ 0"],
    "objective": "Lexicographically minimize fleet use and travel after feasibility is satisfied",
    "hard_rules_to_encode": [
        "Visit customers within windows",
        "Enforce load capacity",
        "Insert required breaks before driving limits are exceeded",
    ],
    "input_fields_to_map": "travel/service times, demands, windows, break duration and driving limits",
    "candidate_definition": "One complete legal driver route including explicit breaks",
    "semantic_check": "The basic VRPTW runner has no break-state model. Treating breaks as ordinary waiting silently changes the problem.",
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
