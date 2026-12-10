"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "quadratic-assignment-problem-qap",
    "decision_variables": ["π: bijection from facilities to locations"],
    "objective": "min Σ_iΣ_j flow[i,j]·distance[π(i),π(j)]",
    "hard_rules_to_encode": [
        "Use every facility and location exactly once",
        "Preserve directed flow and distance conventions",
        "Evaluate all pair interactions consistently",
    ],
    "input_fields_to_map": "flow matrix and location-distance matrix",
    "candidate_definition": "A partial assignment block with global pair-interaction terms",
    "semantic_check": "This is not linear assignment: a location's cost depends on where other facilities are placed.",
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
