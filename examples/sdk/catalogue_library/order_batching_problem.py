"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "order-batching-problem",
    "decision_variables": ["batch[o]: assigned order batch"],
    "objective": "min sum of S-shape batch travel distances",
    "hard_rules_to_encode": [
        "Assign each order to one batch",
        "Respect item-count carrying capacity",
        "Evaluate each batch under the same routing policy",
    ],
    "input_fields_to_map": "order item locations, aisle geometry, picker capacity, depot",
    "candidate_definition": "One complete feasible batch with its S-shape route cost",
    "semantic_check": "Replacing the routing policy with Euclidean distances changes the objective.",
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
