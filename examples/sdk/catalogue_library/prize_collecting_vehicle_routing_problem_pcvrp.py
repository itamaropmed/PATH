"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "prize-collecting-vehicle-routing-problem-pcvrp",
    "decision_variables": ["visit[i] ∈ {0,1}", "route[v]"],
    "objective": "Declared priorities: minimize fleet, maximize prize, minimize distance",
    "hard_rules_to_encode": [
        "Visit selected customers at most once",
        "Cover the minimum required demand",
        "Respect vehicle capacities and depot return",
    ],
    "input_fields_to_map": "prizes, demands, minimum service threshold, distances and fleet",
    "candidate_definition": "A prize-bearing route covering a customer subset",
    "semantic_check": "Exact coverage of every customer would remove the optional-service decision and change the problem.",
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
