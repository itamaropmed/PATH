"""Synthetic new-client mapping and explicit day/week decomposition; no private client inputs."""

from pathopt import (
    CalibrationConfig,
    DataContract,
    DecompositionSpec,
    FieldMap,
    PluginSpec,
    Reference,
    SolveConfig,
    TableMap,
    explore,
    run_for,
)
from pathopt.templates import build


def normalize(patient_column, tables):
    contract = DataContract(
        tables={
            "patients": TableMap(source="patients", fields={"id": FieldMap(source=patient_column)}),
            "requests": TableMap(
                source="requests",
                fields={
                    "id": FieldMap(source="request"),
                    "patient": FieldMap(source=patient_column),
                    "day": FieldMap(source="day", kind="integer"),
                    "duration": FieldMap(source="duration", kind="integer"),
                },
                references={"patient": Reference(table="patients")},
            ),
        }
    )
    return contract.map(tables).require_valid()


def main():
    for column in ("patient_id", "PatientNumber"):
        data = normalize(
            column,
            {
                "patients": [{column: "synthetic-p1"}],
                "requests": [
                    {"request": "s1", column: "synthetic-p1", "day": 0, "duration": 45},
                    {"request": "s2", column: "synthetic-p1", "day": 1, "duration": 30},
                ],
            },
        )
        daily = DecompositionSpec(keys=("patient", "day")).partition(data["requests"])
        weekly = DecompositionSpec(keys=("patient",)).partition(data["requests"])
        print(column, "patient-day partitions:", len(daily), "patient-week partitions:", len(weekly))
    # Separate solver demonstration. This bounded knapsack is not a complete rehabilitation scheduler.
    problem = build(
        "knapsack",
        {
            "capacity": 5,
            "items": [{"id": "a", "weight": 2, "value": 4}, {"id": "b", "weight": 3, "value": 5}],
        },
    )
    config = SolveConfig(
        alpha=8,
        checkpoint_interval_s=0.1,
        generators=(PluginSpec(name="portfolio"),),
        selector=PluginSpec(name="milp"),
    )
    result = run_for(problem, 0.4, config=config)
    print("Timed portfolio + SCIP:", result.status, result.objective.raw)
    calibration = explore(
        problem, config=config, exploration=CalibrationConfig(time_limit_s=0.4, checkpoints=6)
    )
    print("Alpha exploration:", calibration.status, calibration.reason)


if __name__ == "__main__":
    main()
