"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "workforce-scheduling-problem",
    "decision_variables": ["assignment[agent,task,time] ∈ {0,1}"],
    "objective": "Minimize the declared ordered staffing-gap objectives",
    "hard_rules_to_encode": [
        "Respect agent availability and qualifications",
        "Prevent simultaneous agent assignments",
        "Evaluate time-varying staffing requirements",
    ],
    "input_fields_to_map": "agent calendars/skills, task durations and demand by day/time/task",
    "candidate_definition": "One agent's weekly assignment schedule with demand-coverage contributions",
    "semantic_check": "The bounded workforce toy builder is not the full published weekly-demand model; preserve its multi-priority semantics.",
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
