"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "inventory-routing-problem-irp",
    "decision_variables": ["delivery[i,t] ≥ 0", "inventory[i,t] ≥ 0", "route[v,t]"],
    "objective": "min declared routing and inventory-holding cost",
    "hard_rules_to_encode": [
        "Balance inventory between periods",
        "Prevent stockouts and inventory overflow",
        "Respect vehicle capacities and customer delivery rules",
    ],
    "input_fields_to_map": "initial stocks, consumption, storage limits, holding costs, travel costs, planning horizon",
    "candidate_definition": "A period route with quantities and inventory effects",
    "semantic_check": "A collection of independent CVRPs omits inter-period stock constraints and holding costs.",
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
