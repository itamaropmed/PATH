"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "time-dependent-routing-problem-with-time-windows-tdcvrptw",
    "decision_variables": ["route[v]", "departure[i]", "arrival[i]"],
    "objective": "Declared fleet-first and travel objectives with explicit window feasibility",
    "hard_rules_to_encode": [
        "Choose each leg's travel time from its departure period",
        "Respect customer coverage, capacity and windows",
        "Return to the depot",
    ],
    "input_fields_to_map": "time-band travel matrices, demands, service times and opening windows",
    "candidate_definition": "A complete route carrying recursively computed time-band arrivals",
    "semantic_check": "A single average travel matrix is not an exact replacement for time-dependent travel.",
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
