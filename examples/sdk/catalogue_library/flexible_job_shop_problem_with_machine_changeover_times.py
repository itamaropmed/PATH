"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "flexible-job-shop-problem-with-machine-changeover-times",
    "decision_variables": ["machine[o] ∈ eligible[o]", "start[o] ≥ 0"],
    "objective": "min Cmax",
    "hard_rules_to_encode": [
        "Respect eligible machines and unary capacity",
        "Preserve each job's order",
        "Add the machine-to-machine changeover between consecutive job operations",
    ],
    "input_fields_to_map": "machine-dependent durations, compatibility, changeover matrix",
    "candidate_definition": "One job's machine route with operation starts",
    "semantic_check": "This is a transfer/changeover between operations of a job, not setup between consecutive operations on one machine.",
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
