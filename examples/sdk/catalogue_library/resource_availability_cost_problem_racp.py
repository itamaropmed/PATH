"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "resource-availability-cost-problem-racp",
    "decision_variables": ["capacity[r] ∈ bounded integers", "start[i] ≥ 0"],
    "objective": "min Σ unit_cost[r]·capacity[r]",
    "hard_rules_to_encode": [
        "Complete the project before its deadline",
        "Preserve activity precedences",
        "Keep simultaneous load within chosen capacity",
    ],
    "input_fields_to_map": "durations, demands, precedence, capacity unit costs and deadline",
    "candidate_definition": "A schedule candidate with its resource-capacity requirement",
    "semantic_check": "Minimizing makespan at fixed capacity solves a different problem.",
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
