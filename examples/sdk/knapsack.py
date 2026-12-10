"""Single-capacity knapsack through native generation and the validated PATH bank."""

import os
from pathlib import Path

from pathopt import KnapsackModel


def main():
    model = KnapsackModel(weights=(3, 4, 5), values=(4, 5, 10), capacity=7)
    executable = os.environ.get(
        "PATHOPT_KNAPSACK_BIN",
        str(Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-knapsack"),
    )
    result = model.solve(seconds=5, workers=1, seed=0, executable=executable)
    if result.errors:
        raise RuntimeError(result.errors)
    print("selected:", result.solution)
    print("profit:", model.evaluate(result.solution))
    print("proof scope:", result.proof_scope, "bound:", result.bound)


if __name__ == "__main__":
    main()
