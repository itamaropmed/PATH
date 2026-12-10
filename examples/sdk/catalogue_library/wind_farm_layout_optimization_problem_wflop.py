"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "wind-farm-layout-optimization-problem-wflop",
    "decision_variables": ["site[turbine] ∈ admissible grid positions"],
    "objective": "max annual energy production",
    "hard_rules_to_encode": [
        "Keep turbines inside the allowed region",
        "Respect pairwise separation",
        "Place the requested number of distinct turbines",
    ],
    "input_fields_to_map": "admissible sites, wind distribution, turbine properties and wake evaluator",
    "candidate_definition": "A complete layout or spatial block with global wake interactions",
    "semantic_check": "Independent per-turbine energy scores ignore wake losses and cannot reproduce the joint evaluator.",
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
