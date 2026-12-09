"""Seven original-rule public-data models, through PATH's bank/hypergraph pipeline."""

import argparse
import json

from pathopt import (
    read_discrete,
    FacilityLocation,
    CapacitatedFacilityLocation,
    QuadraticAssignment,
    CarSequencing,
    AssemblyLineBalancing,
    SteelSlab,
    SocialGolfer,
)


def synthetic():
    return [
        FacilityLocation(distance=((0, 3), (3, 0)), p=1),
        CapacitatedFacilityLocation(capacity=(2, 2), demand=(1, 1), opening=(1, 1), costs=((1, 2), (2, 1))),
        QuadraticAssignment(distance=((0, 1), (2, 0)), flow=((0, 2), (3, 0))),
        CarSequencing(counts=(2, 2), options=((0,), (1,)), limits=(1,), windows=(2,)),
        AssemblyLineBalancing(durations=(1, 2, 1), cycle=3, precedences=((0, 2),)),
        SteelSlab(capacities=(2, 4), weights=(1, 1, 2), colors=(1, 2, 3), color_count=3),
        SocialGolfer(groups=2, group_size=2, weeks=2),
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input")
    parser.add_argument("--family", choices=["flp", "cflp", "qap", "car", "salbp", "steel", "social"])
    parser.add_argument("--seconds", type=float, default=1)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--generation", choices=["auto", "algebraic", "native", "hybrid"], default="auto")
    parser.add_argument("--native-executable")
    parser.add_argument("--keep-searching-after-proof", action="store_true")
    args = parser.parse_args()
    if args.input and not args.family:
        parser.error("--family is required for a public input")
    instances = (
        [read_discrete(args.input, args.family)]
        if args.input
        else [instance for instance in synthetic() if args.family is None or instance.family == args.family]
    )
    for instance in instances:
        result = instance.solve(
            args.seconds,
            workers=args.workers,
            generation=args.generation,
            executable=args.native_executable,
            stop_when_proven=not args.keep_searching_after_proof,
        )
        if result.errors or result.solution is None:
            raise RuntimeError(result.errors or "No feasible solution found")
        assert instance.evaluate(result.solution) == result.objective
        print(
            json.dumps(
                dict(
                    family=instance.family,
                    objective=result.objective,
                    solution=result.solution,
                    proof_scope=result.proof_scope,
                )
            )
        )


if __name__ == "__main__":
    main()
