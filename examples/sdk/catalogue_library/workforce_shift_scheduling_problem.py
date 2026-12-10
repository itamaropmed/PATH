"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "workforce-shift-scheduling-problem",
    "decision_variables": ["shift[agent,k]", "assignment[activity,agent] ∈ {0,1}"],
    "objective": "Minimize understaffing, then total working time",
    "hard_rules_to_encode": [
        "Respect activity and agent availability",
        "Limit shifts per agent per day",
        "Enforce minimum rest between consecutive shifts",
    ],
    "input_fields_to_map": "activity durations/windows, agent calendars, daily shift limits and break rules",
    "candidate_definition": "One agent's complete legal shift pattern",
    "semantic_check": "Working span, paid time and activity processing time are different quantities and must be defined explicitly.",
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
