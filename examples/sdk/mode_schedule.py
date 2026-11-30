"""Small mode-aware scheduling example; no private data or solver license required."""

from pathopt import ExecutionMode, ModeScheduleModel, ModeTask


def main():
    problem = ModeScheduleModel(
        tasks=(
            ModeTask(
                id="prepare",
                modes=(
                    ExecutionMode(duration=3, demands={"machine": 1}, consumption={"material": 2}),
                    ExecutionMode(duration=5, demands={"machine": 1}, consumption={"material": 1}),
                ),
            ),
            ModeTask(id="finish", modes=(ExecutionMode(duration=2, demands={"machine": 1}),)),
        ),
        capacities={"machine": 1},
        budgets={"material": 2},
        precedence=(("prepare", "finish"),),
    )
    result = problem.solve(seconds=2, workers=4, continuous=True, capture_hypergraph=True)
    if result.solution is not None:
        print("makespan:", problem.evaluate(result.solution))
    print("status:", result.status, "proof scope:", result.proof_scope)


if __name__ == "__main__":
    main()
