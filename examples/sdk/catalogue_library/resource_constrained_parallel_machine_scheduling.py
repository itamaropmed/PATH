"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "resource-constrained-parallel-machine-scheduling",
    "decision_variables": ["machine[i]", "resource_units[i]", "start[i]"],
    "objective": "min Cmax",
    "hard_rules_to_encode": [
        "Each machine processes one task at a time",
        "Shared simultaneous resource use stays within its limit",
        "Respect sequence setups and resource-dependent duration",
    ],
    "input_fields_to_map": "resource allocation bounds, duration functions, setup times and machine count",
    "candidate_definition": "A machine schedule including task allocations and durations",
    "semantic_check": "Neither fixed-duration PMS nor unary machine capacity captures the nonlinear resource-duration tradeoff.",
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
