"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "simple-assembly-line-balancing-problem-salbp",
    "decision_variables": ["station[i] ∈ ordered station IDs"],
    "objective": "min number of workstations",
    "hard_rules_to_encode": [
        "Assign each task once",
        "Respect station cycle-time limits",
        "Put each predecessor in the same or an earlier station",
    ],
    "input_fields_to_map": "task durations, cycle time and precedence graph",
    "candidate_definition": "One precedence-compatible station task set",
    "semantic_check": "Precedence permits two related tasks in the same station; requiring strictly different stations is too restrictive.",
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
