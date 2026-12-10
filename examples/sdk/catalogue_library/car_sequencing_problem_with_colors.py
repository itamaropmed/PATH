"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "car-sequencing-problem-with-colors",
    "decision_variables": ["π: car order", "color_run[k]: consecutive paint run"],
    "objective": "Use the declared lexicographic option-violation and paint-change objectives",
    "hard_rules_to_encode": [
        "Preserve all car-class quantities",
        "Evaluate high- and low-priority option windows",
        "Enforce or price paint-cleaning and batch limits as specified",
    ],
    "input_fields_to_map": "option matrices, priorities, colors, batch/cleaning limits",
    "candidate_definition": "A color-aware sequence segment with boundary option and run state",
    "semantic_check": "Priority levels and paint limits must be taken from the selected instance; one weighted sum is not automatically equivalent.",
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
