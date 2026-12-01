"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "stochastic-job-shop-scheduling-problem",
    "decision_variables": ["order[m]: common operation sequence", "start[o,s] ≥ 0"],
    "objective": "min max_s Cmax[s]",
    "hard_rules_to_encode": [
        "Use one sequence decision across scenarios",
        "Respect job precedence in each scenario",
        "Respect machine capacity in each scenario",
    ],
    "input_fields_to_map": "scenario processing-time arrays and common job-machine structure",
    "candidate_definition": "A common sequence block evaluated under every scenario",
    "semantic_check": "Allowing a different optimized order per scenario would give a clairvoyant lower bound, not the intended robust decision.",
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
