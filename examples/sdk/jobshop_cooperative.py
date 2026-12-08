"""Run the PATH bank/master with a complete CP proof source; native warm search is optional."""

from pathopt import PluginSpec
from pathopt.schedule_templates import flexible_jobs


def main():
    # Both jobs visit machine 0 then machine 1. Their original work/chain
    # lower bound is 4; exhaustive scheduling and the complete model give 6.
    model = flexible_jobs([[[(0, 2)], [(1, 2)]], [[(0, 2)], [(1, 2)]]], 2)
    result = model.solve(
        seconds=3,
        workers=2,
        seed=0,
        capture_hypergraph=True,
        generators=(
            PluginSpec(
                name="mode_schedule_jobshop_cooperative",
                parameters={"native_fraction": 0},
            ),
        ),
    )
    assert not result.errors and model.evaluate(result.solution) == 6
    assert result.proof_scope == "global" and result.hypergraph["nodes"]
    print("makespan:", result.objective.raw["makespan"])
    print("scope:", result.proof_scope, "API seconds:", round(result.elapsed_s, 4))


if __name__ == "__main__":
    main()
