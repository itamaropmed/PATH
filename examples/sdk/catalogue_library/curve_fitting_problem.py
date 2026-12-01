"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "curve-fitting-problem",
    "decision_variables": ["a,b,c,d ∈ bounded reals: curve parameters"],
    "objective": "min Σ_i(a·sin(b−x[i])+c·x[i]²+d−y[i])²",
    "hard_rules_to_encode": [
        "Respect parameter bounds",
        "Evaluate residuals on fixed observations",
        "Preserve any declared curve restrictions",
    ],
    "input_fields_to_map": "observed x/y pairs, parameter bounds, residual weighting policy",
    "candidate_definition": "One complete parameter vector evaluated on the dataset",
    "semantic_check": "Changing the function family or residual loss changes the benchmark; an arbitrary regression fit is not the same model.",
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
