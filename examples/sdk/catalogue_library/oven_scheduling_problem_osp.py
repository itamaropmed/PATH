"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "oven-scheduling-problem-osp",
    "decision_variables": ["oven[b]", "jobs[b]", "start[b]", "duration[b]"],
    "objective": "min weighted processing time, tardy-job count, setup cost and setup time",
    "hard_rules_to_encode": [
        "Batch jobs share the required attribute",
        "Respect oven capacity and job processing-time intersections",
        "Observe releases, availability and attribute-dependent setups",
    ],
    "input_fields_to_map": "job sizes/attributes/windows, oven capacities/calendars, processing ranges, setup tables, weights",
    "candidate_definition": "One oven's complete attribute-aware batch schedule",
    "semantic_check": "A generic batch scheduler without calendars, duration ranges and setup terms is not this oven benchmark.",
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
