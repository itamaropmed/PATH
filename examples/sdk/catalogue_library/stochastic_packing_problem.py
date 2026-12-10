"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "stochastic-packing-problem",
    "decision_variables": ["bin[i] ∈ bins", "max_load[s] ≥ 0"],
    "objective": "min 90th percentile of scenario maximum-bin loads",
    "hard_rules_to_encode": [
        "Assign every item once",
        "Evaluate the same assignment across all scenarios",
        "Use the specified percentile definition",
    ],
    "input_fields_to_map": "scenario item weights, bin count and percentile policy",
    "candidate_definition": "One bin's item set with per-scenario load contributions",
    "semantic_check": "This example has no hard bin capacity. Optimizing average or worst-case load changes its percentile objective.",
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
