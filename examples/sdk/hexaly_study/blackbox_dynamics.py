"""Isolated licensed behavior experiments; never imported by PATH generation.

Snapshots expose best-so-far changes, not rejected moves or private solver state.
Warm restart includes rebuilding a new optimizer, so it is not a pure state ablation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import time
from pathlib import Path

from pathopt.budget import Budget
from pathopt.discrete_templates import read_discrete
from pathopt.errors import BudgetExpired
from .discrete_campaign import Trace, solve_hexaly
from .hexaly_backend import license_token

ARMS = ("continuous", "warm_same_seed", "warm_new_seed", "perturb_new_seed")


def perturb(sequence, seed, swaps=3):
    values = list(sequence)
    rng = random.Random(seed)
    if len(values) > 1:
        for _ in range(swaps):
            a, b = rng.sample(range(len(values)), 2)
            values[a], values[b] = values[b], values[a]
    return values


class SnapshotTrace(Trace):
    def __init__(self, instance, started):
        super().__init__(instance, started)
        self.snapshots = []

    def record(self, solution, source):
        before = len(self.events)
        previous = self.solution
        super().record(solution, source)
        if len(self.events) > before and len(self.snapshots) < 512:
            self.snapshots.append(
                dict(
                    **self.events[-1],
                    solution=list(solution),
                    normalized_hamming=None
                    if previous is None
                    else sum(a != b for a, b in zip(previous, solution)) / len(solution),
                )
            )


def trial(case, config, seed, arm):
    path = Path(case["path"])
    instance = read_discrete(path, "car")
    queue = time.monotonic()
    with license_token(Budget.seconds(120, config["workers"])):
        waited = time.monotonic() - queue
        started = time.monotonic()
        budget = Budget.seconds(config["seconds"], config["workers"])
        trace = SnapshotTrace(instance, started)
        stages = []
        errors = []
        initial = instance.initial()
        trace.record(initial, "common_seed")
        try:
            if arm == "continuous":
                solve_hexaly(instance.build(budget), budget, initial, trace, seed)
            else:
                prefix = budget.child(config["split_seconds"])
                solve_hexaly(instance.build(prefix), prefix, initial, trace, seed)
                stages.append(dict(stage="prefix", seconds=time.monotonic() - started, objective=trace.best))
                warm = list(trace.solution)
                next_seed = seed if arm == "warm_same_seed" else seed + 1009
                if arm == "perturb_new_seed":
                    warm = perturb(warm, seed + 4001, config.get("swaps", 3))
                stages.append(
                    dict(
                        stage="restart_seed",
                        seconds=time.monotonic() - started,
                        objective=instance.evaluate(warm),
                        normalized_hamming=sum(a != b for a, b in zip(warm, trace.solution)) / len(warm),
                    )
                )
                budget.check()
                solve_hexaly(instance.build(budget), budget, warm, trace, next_seed)
        except BudgetExpired:
            pass
        except Exception as exc:
            errors.append(type(exc).__name__ + ": " + str(exc))
        final = instance.evaluate(trace.solution)
        assert final == trace.best
        cutoff = [event for event in trace.events if event["seconds"] <= config["seconds"]]
        return dict(
            instance=path.name,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            arm=arm,
            seed=seed,
            budget_s=config["seconds"],
            workers=config["workers"],
            license_wait_s=waited,
            elapsed_s=time.monotonic() - started,
            objective=final,
            objective_at_budget=cutoff[-1]["objective"],
            solution=trace.solution,
            trace=trace.events,
            observed_incumbents=trace.snapshots,
            stages=stages,
            errors=errors,
            original_validated=True,
            scope="Best-so-far callbacks; no rejected/internal moves observed. Restart includes new-model cost.",
        )


def validate_config(config):
    if (
        type(config.get("workers")) is not int
        or not 1 <= config["workers"] <= 128
        or any(
            type(config.get(k)) not in (int, float) or not math.isfinite(config[k]) or config[k] <= 0
            for k in ("seconds", "split_seconds")
        )
        or not config["split_seconds"] < config["seconds"]
        or not isinstance(config.get("seeds"), list)
        or not config["seeds"]
        or len(set(config["seeds"])) != len(config["seeds"])
        or any(type(seed) is not int or not 0 <= seed < 2**31 - 1009 for seed in config["seeds"])
        or type(config.get("swaps", 3)) is not int
        or not 0 <= config.get("swaps", 3) <= 100
    ):
        raise ValueError("invalid behavior-probe budget/seeds/perturbation")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = json.loads(args.manifest.read_text())
    validate_config(config)
    result = dict(configuration=config, trials=[])
    for index, case in enumerate(config["cases"]):
        for seed in config["seeds"]:
            shift = (index + seed) % len(ARMS)
            for arm in ARMS[shift:] + ARMS[:shift]:
                row = trial(case, config, seed, arm)
                result["trials"].append(row)
                temp = args.output.with_suffix(".tmp")
                temp.write_text(json.dumps(result, indent=2))
                temp.replace(args.output)
                print(case["path"], seed, arm, len(result["trials"]), flush=True)


if __name__ == "__main__":
    main()
