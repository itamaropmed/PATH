"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "preemptive-resource-constrained-project-scheduling-problem-prcpsp",
    "decision_variables": ["segments[i]: ordered execution intervals"],
    "objective": "min Cmax",
    "hard_rules_to_encode": [
        "Accumulate each activity's required processing work",
        "Prevent invalid overlapping segments of one activity",
        "Respect renewable capacity and completion-before-successor precedence",
    ],
    "input_fields_to_map": "activity work, demands, capacities, precedence and preemption rules",
    "candidate_definition": "An activity's full segment schedule",
    "semantic_check": "The nonpreemptive ProjectModel cannot substitute a single continuous interval for a preemptive activity.",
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
