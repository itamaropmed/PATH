"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "traveling-salesman-problem-with-draft-limits-tspdl",
    "decision_variables": ["π: port order", "remaining_load[k] ≥ 0"],
    "objective": "min total sailing distance",
    "hard_rules_to_encode": [
        "Visit every port once",
        "Update remaining cargo after deliveries",
        "Respect each visited port's draft limit",
    ],
    "input_fields_to_map": "directed port distances, delivery quantities and draft thresholds",
    "candidate_definition": "A port-order segment with incoming and outgoing load state",
    "semantic_check": "Draft feasibility depends on route position and remaining load, not just a route-wide capacity total.",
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
