"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "smallest-circle-problem",
    "decision_variables": ["cx,cy ∈ reals", "radius ≥ 0"],
    "objective": "min radius",
    "hard_rules_to_encode": [
        "Every point lies within the circle",
        "Use one consistent Euclidean distance convention",
        "Respect any explicit center bounds",
    ],
    "input_fields_to_map": "a fixed set of two-dimensional point coordinates",
    "candidate_definition": "One center/radius vector evaluated against every point",
    "semantic_check": "The enclosing radius is a maximum distance, not a sum-of-distance facility-location objective.",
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
