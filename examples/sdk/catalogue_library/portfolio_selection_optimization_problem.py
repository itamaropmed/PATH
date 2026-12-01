"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "portfolio-selection-optimization-problem",
    "decision_variables": ["w[i] ∈ [0,1]: portfolio share"],
    "objective": "min wᵀΣw",
    "hard_rules_to_encode": [
        "Invest the full budget Σw=1",
        "Achieve the required expected return",
        "Respect any declared position bounds",
    ],
    "input_fields_to_map": "asset expected returns, covariance matrix and return target",
    "candidate_definition": "One complete weight vector or coupled asset block",
    "semantic_check": "The covariance cross terms are global. Independent per-asset risk scores do not reproduce portfolio variance.",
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
