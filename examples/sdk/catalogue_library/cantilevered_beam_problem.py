"""MODEL BLUEPRINT ONLY: this variant has no tested PATH optimizer yet.
--describe prints the domain contract; it does not solve an instance.
"""

import argparse
import json

FORMULATION = {
    "template_id": "cantilevered-beam-problem",
    "decision_variables": ["H,h1,b1,b2 > 0: cross-section dimensions"],
    "objective": "min L·[2h1b1+(H−2h1)b2]",
    "hard_rules_to_encode": [
        "Respect bending-stress and tip-deflection limits",
        "Keep geometric dimensions valid",
        "Apply declared material and load parameters",
    ],
    "input_fields_to_map": "beam length, load, elastic modulus, dimension bounds, stress and deflection tolerances",
    "candidate_definition": "One complete geometry evaluated by the structural function",
    "semantic_check": "An external simulator and its failure policy must be explicit; a surrogate's prediction is not final feasibility validation.",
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
