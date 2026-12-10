"""Runnable BPPC/CBPP public-input examples; no proprietary dependency required."""

import argparse
import json

from pathopt import PackingInstance
from pathopt.packing_templates import read_packing_instance


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input")
    parser.add_argument("--family", choices=["bppc", "cbpp"], default="cbpp")
    parser.add_argument("--seconds", type=float, default=2)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if args.input:
        instances = [read_packing_instance(args.input, args.family)]
    else:
        instances = [
            PackingInstance(family="bppc", capacity=4, weights=(2, 2, 1), conflicts=((0, 1),)),
            PackingInstance(
                family="cbpp", capacity=10, weights=(6, 4, 5, 5), colors=(0, 1, 1, 0), color_count=2
            ),
        ]
    for instance in instances:
        result = instance.solve(args.seconds, workers=args.workers)
        assert result.selected and not result.errors
        bins = [p.payload["items"] for p in result.selected]
        print(
            json.dumps(
                {
                    "family": instance.family,
                    "bins": bins,
                    "objective": instance.evaluate(bins),
                    "proof_scope": result.proof_scope,
                    "elapsed_s": result.elapsed_s,
                }
            )
        )


if __name__ == "__main__":
    main()
