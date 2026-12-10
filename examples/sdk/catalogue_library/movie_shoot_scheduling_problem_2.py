"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "movie-shoot-scheduling-problem-2",
    "decision_variables": ["π: scene order", "first[a],last[a]: actor presence span"],
    "objective": "min actor idle-presence cost plus repeated-location cost",
    "hard_rules_to_encode": [
        "Respect scene precedences",
        "Include every scene exactly once",
        "Compute actor spans and location returns from the full order",
    ],
    "input_fields_to_map": "scene duration/location/cast, actor daily costs, location costs and precedences",
    "candidate_definition": "A scene-order segment with boundary cast and location state",
    "semantic_check": "Costs for an actor spanning multiple segments must be evaluated globally.",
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
