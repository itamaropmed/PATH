"""Real calibration with an honest inconclusive outcome on tiny instances."""

import argparse
import json
from pathopt import CalibrationConfig, PluginSpec, SolveConfig, explore, run_for
from pathopt.templates import build


def make_problem(prefix):
    return build(
        "knapsack",
        {
            "capacity": 9,
            "items": [
                {"id": prefix + str(i), "weight": i % 4 + 1, "value": (i * 7) % 13 + 1} for i in range(10)
            ],
        },
    )


def run(seconds=1, output=None):
    train = make_problem("train-")
    holdout = make_problem("holdout-")
    config = SolveConfig(
        alpha=100,
        workers=1,
        seed=0,
        checkpoint_interval_s=0.05,
        generators=(PluginSpec(name="portfolio"),),
        selector=PluginSpec(name="cpsat"),
    )
    calibration = explore(
        train,
        config=config,
        exploration=CalibrationConfig(
            time_limit_s=seconds,
            checkpoints=20,
            confirmation_fraction=0.2,
            minimum_bank_sizes=6,
            later_checkpoints=3,
            tolerance=0.01,
            objective_scale_floor=1,
        ),
        validation_problems=(holdout,),
    )
    print("Calibration:", calibration.status, calibration.reason)
    if output:
        from pathlib import Path

        Path(output).write_text(calibration.model_dump_json(indent=2))
    if calibration.profile is not None:
        calibration.profile.check(train, config)
        config = config.model_copy(update={"alpha": calibration.profile.alpha_for(train)})
        # Save only a real returned profile; never invent an alpha after inconclusive evidence.
        if output:
            calibration.profile.save(str(output) + ".profile.json")
    result = run_for(train, 0.3, config=config)
    if result.errors or result.objective is None:
        raise RuntimeError(result.errors)
    print("Timed solve:", json.dumps(result.objective.raw))
    return calibration


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=float, default=10)
    p.add_argument("--output")
    args = p.parse_args()
    run(args.seconds, args.output)
