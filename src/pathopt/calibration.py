from __future__ import annotations

import math
import platform
import random
import statistics
from collections.abc import Sequence

from pydantic import Field

from ._version import __version__
from .budget import Budget
from .engine import Optimizer
from .errors import BudgetExpired, ProfileMismatch
from .evaluation import evaluate, validate_selection
from .models import ProgressEvent, SolveConfig, Spec, fingerprint
from .persistence import atomic_json
from .protocols import SearchContext


class CalibrationConfig(Spec):
    time_limit_s: float = Field(gt=0)
    checkpoints: int = Field(default=20, ge=6)
    minimum_bank_sizes: int = Field(default=6, ge=2)
    later_checkpoints: int = Field(default=3, ge=1)
    tolerance: float = Field(default=0.01, ge=0, lt=1)
    objective_scale_floor: float = Field(default=1, gt=0)
    confirmation_fraction: float = Field(default=0.2, gt=0, lt=0.5)


class CalibrationProfile(Spec):
    version: str = "1.0"
    family: str
    semantics: str
    search_fingerprint: str
    paths_per_partition: float = Field(gt=0)
    status: str = "provisional"
    observations: tuple[dict, ...] = ()
    feature_ranges: dict[str, tuple[float, float]] = Field(default_factory=dict)
    python: str = platform.python_version()
    sdk_version: str = __version__
    solver_version: str = "9.15.6755"

    def alpha_for(self, problem):
        return max(len(problem.partitions), math.ceil(self.paths_per_partition * len(problem.partitions)))

    def check(self, problem, config):
        import importlib.metadata

        if (
            self.sdk_version != __version__
            or self.solver_version != importlib.metadata.version("ortools")
            or self.python.split(".")[:2] != platform.python_version().split(".")[:2]
        ):
            raise ProfileMismatch("runtime version changed; recalibrate")
        if self.version != "1.0" or self.status not in ("provisional", "validated"):
            raise ProfileMismatch("profile is not a usable version or status")
        if problem.family != self.family or problem.semantics != self.semantics:
            raise ProfileMismatch("schema, objective, rules or decomposition changed; recalibrate")
        if search_fingerprint(config) != self.search_fingerprint:
            raise ProfileMismatch("generator or selector settings changed; recalibrate")
        for key, (lo, hi) in self.feature_ranges.items():
            if key not in problem.features or not lo <= problem.features[key] <= hi:
                raise ProfileMismatch(f"data-family feature {key!r} is outside the calibrated range")

    def save(self, path):
        atomic_json(path, self.model_dump(mode="json"))

    @classmethod
    def load(cls, path):
        from pathlib import Path

        return cls.model_validate_json(Path(path).read_text())


class CalibrationResult(Spec):
    status: str
    profile: CalibrationProfile | None = None
    observations: tuple[dict, ...] = ()
    reason: str = ""


def search_fingerprint(config):
    return fingerprint(
        {
            "generators": [x.model_dump(mode="json") for x in config.generators],
            "selector": config.selector.model_dump(mode="json"),
            "workers": config.workers,
            "scheduler": config.scheduler,
            "master_workers": config.master_workers,
            "per_partition_limit": config.per_partition_limit,
        }
    )


def plateau_index(trace: Sequence[ProgressEvent], config: CalibrationConfig):
    valid = [(i, e) for i, e in enumerate(trace) if e.phase_values]
    if len({e.active_alpha for _, e in valid}) < config.minimum_bank_sizes:
        return None, "insufficient distinct bank sizes"
    final = valid[-1][1].phase_values
    # Do not compare weighted objectives across different achieved lexicographic floors.
    valid = [
        (i, e) for i, e in valid if all(abs(a - b) <= 1e-8 for a, b in zip(e.phase_values[:-1], final[:-1]))
    ]
    if len(valid) <= config.later_checkpoints:
        return None, "insufficient checkpoints under the final priority floors"
    gain = final[-1] - valid[0][1].phase_values[-1]
    if gain <= 1e-10:
        return None, "no observed improvement; a useful alpha has not been established"
    epsilon = config.tolerance * max(gain, config.objective_scale_floor)
    for position, (i, event) in enumerate(valid):
        later = valid[position + 1 :]
        if len(later) < config.later_checkpoints:
            break
        if all(final[-1] - e.phase_values[-1] <= epsilon for _, e in valid[position:]):
            return i, "empirical plateau"
    return None, "no sustained plateau"


def calibrate(
    problems,
    solve_config: SolveConfig,
    config: CalibrationConfig,
    *,
    optimizer=None,
    validation_problems=(),
    cancel=None,
):
    """Full-budget exploration followed by equal-time, same-seed bank replay confirmation.

    The campaign time limit is shared by all instances and all validation runs, never multiplied silently.
    A family profile is validated only when independent holdout instances also pass.
    """
    problems = tuple(problems)
    validation_problems = tuple(validation_problems)
    if not problems:
        return CalibrationResult(status="inconclusive", reason="no representative instances supplied")
    semantics = {p.semantics for p in [*problems, *validation_problems]}
    if len(semantics) != 1:
        return CalibrationResult(
            status="inconclusive", reason="instances do not share objective/rule semantics"
        )
    optimizer = optimizer or Optimizer()
    total = Budget.seconds(config.time_limit_s, solve_config.workers, cancel)
    observations = []
    ratios = []
    all_instances = [(False, p) for p in problems] + [(True, p) for p in validation_problems]
    for number, (holdout, problem) in enumerate(all_instances):
        instance_seconds = total.remaining / (len(all_instances) - number)
        instance_budget = total.child(instance_seconds)
        exploration_s = instance_seconds * (1 - config.confirmation_fraction)
        snapshots = []
        local_config = solve_config.model_copy(
            update={
                "time_limit_s": exploration_s,
                "checkpoint_interval_s": exploration_s / config.checkpoints,
                "checkpoint_path": None,
            }
        )
        # Holdouts apply the training recommendation rather than choosing another alpha on holdout data.
        if holdout and ratios:
            local_config = local_config.model_copy(
                update={
                    "alpha": max(
                        len(problem.partitions),
                        math.ceil(statistics.median(ratios) * len(problem.partitions)),
                    )
                }
            )

        def capture(event, bank, inc):
            snapshots.append((event, bank, inc))

        capture.interval_s = exploration_s / config.checkpoints
        run = optimizer.solve(problem, local_config, cancel=cancel, full_budget=True, on_snapshot=capture)
        observation = {
            "instance": problem.id,
            "fingerprint": problem.fingerprint,
            "holdout": holdout,
            "seed": solve_config.seed,
            "trace": [e.model_dump(mode="json") for e, _, _ in snapshots],
        }
        if holdout:
            # Validate the saved training sizing rule against a larger-bank solve, not the holdout plateau.
            proposed = len(snapshots[-1][1]) if snapshots else 0
            index = len(snapshots) - 1
            reason = "holdout sized with the training recommendation"
        else:
            index, reason = plateau_index([s[0] for s in snapshots], config)
            proposed = snapshots[index][0].active_alpha if index is not None else 0
        observation["reason"] = reason
        if index is None or not snapshots or run.errors or not run.selected or instance_budget.expired:
            observation["confirmed"] = False
            observations.append(observation)
            continue
        candidate_bank = snapshots[index][1]
        final_bank = snapshots[-1][1]
        if holdout:
            # A holdout comparison needs a larger reference bank. Spend half the remaining time growing it.
            reference_config = solve_config.model_copy(
                update={"time_limit_s": instance_budget.remaining * 0.5, "checkpoint_path": None}
            )
            reference_snapshots = []
            reference = optimizer.solve(
                problem,
                reference_config,
                cancel=cancel,
                full_budget=True,
                on_snapshot=lambda e, b, i: reference_snapshots.append((e, b, i)),
            )
            if reference_snapshots:
                final_bank = reference_snapshots[-1][1]
            if reference.errors:
                observation["confirmed"] = False
                observations.append(observation)
                continue
        replay_registry = optimizer.registry.fork()
        adapter = replay_registry.adapter_for_run(problem.adapter)
        configure = getattr(adapter, "configure_run", None)
        if callable(configure):
            configure(replay_registry)
        binder = getattr(adapter, "bind_budget", None)
        if callable(binder):
            binder(instance_budget)
        adapter.validate_problem(problem)
        context = SearchContext(problem, adapter, replay_registry, random.Random(solve_config.seed))
        reports = []
        replay_seconds = instance_budget.remaining / 2
        for bank in [candidate_bank, final_bank]:
            if total.expired or instance_budget.expired:
                break
            selector = replay_registry.create("selector", solve_config.selector)
            context.rng = random.Random(solve_config.seed)
            try:
                # Neither replay is hinted with solutions discovered after its bank was recorded.
                result = selector.solve(context, bank, instance_budget.child(replay_seconds * 0.9))
                if result.selected and not validate_selection(
                    problem, result.selected, adapter, replay_registry, instance_budget
                ):
                    reports.append(evaluate(problem, result.selected, replay_registry))
            except BudgetExpired:
                break
        confirmed = False
        if len(reports) == 2:
            a, b = reports
            final = run.objective.phase_values[-1]
            initial = next(e.phase_values[-1] for e, _, _ in snapshots if e.phase_values)
            epsilon = config.tolerance * max(final - initial, config.objective_scale_floor)
            confirmed = (
                all(abs(x - y) <= 1e-8 for x, y in zip(a.phase_values[:-1], b.phase_values[:-1]))
                and b.phase_values[-1] - a.phase_values[-1] <= epsilon
            )
        observation.update(
            alpha=proposed,
            partitions=len(problem.partitions),
            confirmed=confirmed,
            replay=[r.model_dump(mode="json") for r in reports],
        )
        observations.append(observation)
        if confirmed and not holdout:
            ratios.append(proposed / len(problem.partitions))
    if not ratios or any(not o.get("confirmed") for o in observations):
        return CalibrationResult(
            status="inconclusive",
            observations=tuple(observations),
            reason="plateau or comparable-budget confirmation was insufficient",
        )
    common = set.intersection(*(set(p.features) for p in problems)) if problems else set()
    ranges = {k: (min(p.features[k] for p in problems), max(p.features[k] for p in problems)) for k in common}
    profile = CalibrationProfile(
        family=problems[0].family,
        semantics=problems[0].semantics,
        search_fingerprint=search_fingerprint(solve_config),
        paths_per_partition=statistics.median(ratios),
        status="validated" if validation_problems else "provisional",
        observations=tuple(observations),
        feature_ranges=ranges,
    )
    return CalibrationResult(status=profile.status, profile=profile, observations=tuple(observations))
