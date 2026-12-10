"""Renewable resources and a precedence DAG, with activity-start paths."""

from pathopt import Activity, ProjectModel, PluginSpec


def make_project():
    return ProjectModel(
        activities=(
            Activity(id="prepare", duration=2, demands={"crew": 1}),
            Activity(id="inspect", duration=3, demands={"crew": 1}),
            Activity(id="assemble", duration=4, demands={"crew": 2}),
        ),
        capacities={"crew": 2},
        precedence=(("prepare", "assemble"), ("inspect", "assemble")),
    )


def run(seconds=1):
    project = make_project()
    result = project.solve(
        seconds=seconds,
        workers=1,
        seed=0,
        alpha=48,
        generators=(PluginSpec(name="project_sgs"), PluginSpec(name="project_lns")),
    )
    if result.errors or not result.selected:
        raise RuntimeError(result.errors or "No feasible schedule")
    starts = {p.partition: p.payload["start"] for p in result.selected}
    makespan = project.evaluate([starts[a.id] for a in project.activities])
    assert starts["assemble"] >= max(starts["prepare"] + 2, starts["inspect"] + 3)
    print("Start times:", starts, "validated makespan:", makespan, "proof:", result.proof_scope)
    return result


if __name__ == "__main__":
    run()
