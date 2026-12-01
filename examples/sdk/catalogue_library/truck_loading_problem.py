"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "truck-loading-problem",
    "decision_variables": ["truck[i]", "slot[i]", "level[i] ∈ {floor,upper}"],
    "objective": "min used trucks",
    "hard_rules_to_encode": [
        "Respect truck weight capacity and slot exclusivity",
        "Enforce all stacking-type rules",
        "Use an upper level only with a full floor level",
    ],
    "input_fields_to_map": "item weights and stacking types, positions per level and truck capacity",
    "candidate_definition": "A complete truck layout with both levels",
    "semantic_check": "A weight-feasible set need not have a legal stacking layout or satisfy the full-floor prerequisite.",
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
