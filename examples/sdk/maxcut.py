"""Declare a signed weighted graph; native proposals feed validated PATH bank selection."""

from pathlib import Path
from pathopt import MaxCutModel


def main():
    binary = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-maxcut"
    graph = MaxCutModel(vertices=3, edges=((0, 1, 3), (1, 2, 4), (0, 2, -2)))
    result = graph.solve(seconds=2, workers=2, seed=0, executable=str(binary), warmup_seconds=0.02)
    if result.errors or result.objective is None:
        raise RuntimeError(result.errors or "no validated cut")
    sides = [p.payload["side"] for p in sorted(result.selected, key=lambda p: int(p.partition))]
    assert graph.evaluate(sides) == result.objective.raw["cut"] == 7
    print("Validated weighted cut:", graph.evaluate(sides), "proof scope:", result.proof_scope)


if __name__ == "__main__":
    main()
