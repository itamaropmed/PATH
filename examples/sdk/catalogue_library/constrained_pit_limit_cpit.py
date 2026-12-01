"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "constrained-pit-limit-cpit",
    "decision_variables": ["period[b] ∈ periods ∪ {unselected}", "take[b] ∈ {0,1}"],
    "objective": "max total period-dependent extraction profit",
    "hard_rules_to_encode": [
        "Extract a chosen block only with its required predecessors",
        "Respect predecessor period ordering",
        "Respect every period resource limit",
    ],
    "input_fields_to_map": "block precedence graph, period profits, resource consumption and period capacities",
    "candidate_definition": "A predecessor-closed extraction choice for a period or block group",
    "semantic_check": "Profit and resource consumption must be charged in the actual extraction period.",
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
