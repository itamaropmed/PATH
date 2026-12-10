"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "flexible-job-shop-problem-with-setup-times-fjsp-sdst",
    "decision_variables": ["machine[o] ∈ eligible[o]", "order[m]: operation sequence", "start[o] ≥ 0"],
    "objective": "min Cmax",
    "hard_rules_to_encode": [
        "Preserve job precedence",
        "Select one compatible machine",
        "Include predecessor-dependent setups in machine non-overlap",
    ],
    "input_fields_to_map": "operation alternatives, durations and machine-specific setup matrices",
    "candidate_definition": "One machine schedule with explicit predecessor and setup state",
    "semantic_check": "Pairwise non-overlap without the correct immediate-predecessor setup encoding is insufficient.",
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
