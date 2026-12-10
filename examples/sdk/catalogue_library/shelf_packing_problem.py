"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "shelf-packing-problem",
    "decision_variables": ["bin[i]", "shelf[b]", "active_shelf[s]"],
    "objective": "Lexicographically minimize shelves then bins",
    "hard_rules_to_encode": [
        "Place every item once",
        "Respect bin and shelf weight limits",
        "Respect shelf category-count limits",
    ],
    "input_fields_to_map": "item sizes/categories, bin capacity, shelf limits",
    "candidate_definition": "A complete shelf pattern containing valid bins",
    "semantic_check": "A flat bin-packing formulation loses the hierarchy and the primary shelf-count objective.",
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
