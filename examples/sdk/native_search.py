"""Build native/pathopt-core first; proposals still pass the normal hypergraph master."""

from pathlib import Path
from pathopt import Activity, PackingModel, ProjectModel


def main():
    binaries = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release"
    packing = PackingModel(sizes=((6,), (4,), (5,), (5,)), capacities=(10,))
    result = packing.solve(
        3,
        workers=4,
        native=True,
        native_executable=str(binaries / "pathopt-packing"),
        initial=[[0], [1, 2], [3]],
    )
    assert not result.errors and result.objective.raw["bins"] == 2
    print("Packing:", result.solution)
    project = ProjectModel(
        activities=(
            Activity(id="a", duration=2, demands={"r": 1}),
            Activity(id="b", duration=2, demands={"r": 1}),
            Activity(id="c", duration=1, demands={"r": 2}),
        ),
        capacities={"r": 2},
        precedence=(("a", "c"), ("b", "c")),
    )
    result = project.solve(
        3, workers=4, native=True, native_executable=str(binaries / "pathopt-project"), initial=[0, 2, 4]
    )
    assert not result.errors and result.objective.raw["makespan"] == 3
    print("Project:", result.solution)


if __name__ == "__main__":
    main()
