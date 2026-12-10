"""Permutation flow shop: all machines process jobs in a common order."""

from pathopt.schedule_templates import flow_shop


def run(seconds=1):
    # Processing time p[j][m]: job j on machine m, in integer minutes.
    processing = [[2, 4, 3], [3, 1, 5], [4, 2, 2], [1, 3, 4]]
    model = flow_shop(processing)
    result = model.solve(
        seconds=seconds, workers=1, seed=0, alpha=64, continuous=False, capture_hypergraph=True
    )
    if result.errors or result.solution is None:
        raise RuntimeError(result.errors or "No feasible flow-shop schedule")
    makespan = model.evaluate(result.solution)
    for task, (mode, start) in zip(model.tasks, result.solution):
        print(task.id, "start:", start, "duration:", task.modes[mode].duration)
    print("Validated makespan:", makespan, "proof:", result.proof_scope)
    return result


if __name__ == "__main__":
    run()
