"""Reusable operator-based searches; domains still own construction, mutation and repair."""

from __future__ import annotations

import math
import sys
import time
from collections import Counter, defaultdict, deque
from copy import deepcopy

from .errors import CheckpointError, ConfigurationError, UnsupportedFeature, ValidationError
from .models import PathCandidate, PluginSpec, SolutionProposal


def _finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def require_operators(adapter, *names):
    missing = [n for n in names if not callable(getattr(adapter, n, None))]
    if missing:
        raise UnsupportedFeature("search requires adapter operators: " + ", ".join(missing))


def partition_order(ctx):
    """Spend initial generation effort on uncovered/underrepresented partitions first."""
    counts = Counter(p.partition for p in ctx.bank)
    return tuple(sorted(ctx.problem.partitions, key=lambda key: counts[key]))


class RandomRestartGenerator:
    cooperative = True
    stateless = True

    def __init__(self, batch_size=64):
        if type(batch_size) is not int or batch_size < 1:
            raise ConfigurationError("batch_size must be positive")
        self.batch_size = batch_size

    def generate(self, ctx, budget):
        require_operators(ctx.adapter, "random_candidate", "repair")
        partitions = partition_order(ctx)
        for i in range(self.batch_size):
            if budget.expired:
                break
            key = partitions[i % len(partitions)]
            path = ctx.adapter.random_candidate(ctx.problem, key, ctx.rng)
            path = ctx.adapter.repair(ctx.problem, path, ctx.rng)
            if path is not None and ctx.valid(path):
                yield path


class TabuGenerator:
    cooperative = True

    def __init__(self, tenure=12, neighbors=8, batch_size=32, restart_after=0):
        if any(type(n) is not int or n < 1 for n in (tenure, neighbors, batch_size)):
            raise ConfigurationError("tabu settings must be positive integers")
        if type(restart_after) is not int or restart_after < 0:
            raise ConfigurationError("restart_after must be a nonnegative integer")
        self.restart_after = restart_after
        self.stalls = {}
        self.restart_attempts = self.restarts = 0
        self.tenure, self.neighbors, self.batch_size = tenure, neighbors, batch_size
        self.current, self.best = {}, {}
        self.tabu = defaultdict(lambda: deque(maxlen=self.tenure))

    def checkpoint_state(self):
        return {
            "current": {k: p.model_dump(mode="json") for k, p in self.current.items()},
            "best": {k: p.model_dump(mode="json") for k, p in self.best.items()},
            "tabu": {k: list(v) for k, v in self.tabu.items()},
            "restart_after": self.restart_after,
            "stalls": dict(self.stalls),
            "restart_attempts": self.restart_attempts,
            "restarts": self.restarts,
        }

    def restore_state(self, state):
        if state.get("restart_after", 0) != self.restart_after:
            raise CheckpointError("tabu restart policy changed")
        stalls = state.get("stalls", {})
        counters = [*stalls.values(), state.get("restart_attempts", 0), state.get("restarts", 0)]
        if any(type(v) is not int or v < 0 for v in counters):
            raise CheckpointError("invalid tabu restart state")
        self.stalls = dict(stalls)
        self.restart_attempts, self.restarts = counters[-2:]
        self.current = {k: PathCandidate.model_validate(p) for k, p in state["current"].items()}
        self.best = {k: PathCandidate.model_validate(p) for k, p in state["best"].items()}
        self.tabu = defaultdict(
            lambda: deque(maxlen=self.tenure),
            {k: deque(v, maxlen=self.tenure) for k, v in state["tabu"].items()},
        )

    def generate(self, ctx, budget):
        require_operators(ctx.adapter, "random_candidate", "mutate", "repair")
        partitions = partition_order(ctx)
        for i in range(self.batch_size):
            if budget.expired:
                break
            key = partitions[i % len(partitions)]
            old = self.current.get(key)
            if old is not None and self.restart_after and self.stalls.get(key, 0) >= self.restart_after:
                self.restart_attempts += 1
                restarted = ctx.adapter.repair(
                    ctx.problem, ctx.adapter.random_candidate(ctx.problem, key, ctx.rng), ctx.rng
                )
                if restarted is not None and restarted.partition == key and ctx.valid(restarted):
                    self.restarts += int(restarted.id != old.id)
                    old = restarted
                    self.tabu[key].clear()
                    self.stalls[key] = 0
                    yield restarted
            if old is None:
                old = ctx.adapter.repair(
                    ctx.problem, ctx.adapter.random_candidate(ctx.problem, key, ctx.rng), ctx.rng
                )
            if old is None or not ctx.valid(old):
                continue
            best = max((self.best.get(key, old), old), key=ctx.rank)
            choices = []
            for _ in range(self.neighbors):
                if budget.expired:
                    break
                p = ctx.adapter.repair(ctx.problem, ctx.adapter.mutate(ctx.problem, old, ctx.rng), ctx.rng)
                if p is None or p.partition != key or not ctx.valid(p):
                    continue
                # Aspiration permits a tabu move that improves the best local lexicographic rank.
                if p.id not in self.tabu[key] or ctx.rank(p) > ctx.rank(best):
                    choices.append(p)
                yield p
            path = max(choices, key=ctx.rank) if choices else old
            self.current[key] = path.model_copy(deep=True)
            self.tabu[key].append(path.id)
            self.best[key] = max((best, path), key=ctx.rank).model_copy(deep=True)
            self.stalls[key] = 0 if ctx.rank(path) > ctx.rank(best) else self.stalls.get(key, 0) + 1
            yield path

    @property
    def diagnostics(self):
        return {
            "restart_after": self.restart_after,
            "restart_attempts": self.restart_attempts,
            "restarts": self.restarts,
            "stalled_partitions": sum(v > 0 for v in self.stalls.values()),
        }


class PortfolioGenerator:
    """Budgeted operator allocation; rewards never alter the business objective."""

    cooperative = True

    def __init__(
        self,
        strategies=None,
        exploration=1.0,
        recent_limit=4096,
        reward_mode="novelty",
        phase_scales=None,
        effort_floor_s=0.001,
    ):
        if (
            type(exploration) not in (int, float)
            or not _finite_number(exploration)
            or exploration < 0
            or type(recent_limit) is not int
            or not 1 <= recent_limit <= sys.maxsize
            or type(effort_floor_s) not in (int, float)
            or not _finite_number(effort_floor_s)
            or effort_floor_s <= 0
        ):
            raise ConfigurationError("invalid portfolio configuration")
        if reward_mode not in ("novelty", "incumbent", "improvement_rate"):
            raise ConfigurationError("reward_mode must be novelty, incumbent or improvement_rate")
        if phase_scales is not None and (
            not isinstance(phase_scales, (list, tuple))
            or not phase_scales
            or any(not _finite_number(v) or v <= 0 for v in phase_scales)
        ):
            raise ConfigurationError("phase_scales must contain finite positive values")
        if (reward_mode == "improvement_rate") != (phase_scales is not None):
            raise ConfigurationError(
                "improvement_rate requires explicit phase_scales; other modes do not use them"
            )
        self.reward_mode = reward_mode
        self.phase_scales = tuple(phase_scales) if phase_scales is not None else None
        self.effort_floor_s = effort_floor_s
        self.owners = {}
        self.feedback_events = self.credited_events = 0
        self.specs = tuple(
            PluginSpec.model_validate(s)
            for s in (
                strategies
                if strategies is not None
                else [{"name": "cpsat_lns"}, {"name": "ga"}, {"name": "sa"}, {"name": "tabu"}]
            )
        )
        if not self.specs or any(s.name == "portfolio" for s in self.specs):
            raise ConfigurationError("portfolio requires non-recursive strategies")
        self.exploration, self.recent_limit = exploration, recent_limit
        self.children = None
        self.trials = [0] * len(self.specs)
        self.rewards = [0.0] * len(self.specs)
        self.elapsed = [0.0] * len(self.specs)
        self.worker_seconds = [0.0] * len(self.specs)
        self.recent = deque(maxlen=recent_limit)
        self._pending = None

    def _configuration(self):
        return {
            "strategies": [s.model_dump(mode="json") for s in self.specs],
            "exploration": self.exploration,
            "recent_limit": self.recent_limit,
            "phase_scales": list(self.phase_scales) if self.phase_scales is not None else None,
            "effort_floor_s": self.effort_floor_s,
        }

    def checkpoint_state(self):
        states = deepcopy(self._pending) if self._pending is not None else []
        if self.children is not None:
            states = []
            for child in self.children:
                dump = getattr(child, "checkpoint_state", None)
                if dump is None and not getattr(child, "stateless", False):
                    raise CheckpointError("portfolio child needs checkpoint state or stateless declaration")
                states.append(deepcopy(dump()) if dump else None)
        return {
            "schema_version": 2,
            "configuration": self._configuration(),
            "reward_mode": self.reward_mode,
            "owners": dict(self.owners),
            "feedback_events": self.feedback_events,
            "credited_events": self.credited_events,
            "trials": list(self.trials),
            "rewards": list(self.rewards),
            "elapsed": list(self.elapsed),
            "worker_seconds": list(self.worker_seconds),
            "recent": list(self.recent),
            "children": states,
        }

    def restore_state(self, state):
        if not isinstance(state, dict):
            raise CheckpointError("invalid portfolio checkpoint")
        if state.get("reward_mode", "novelty") != self.reward_mode:
            raise CheckpointError("portfolio reward policy changed")
        version = state.get("schema_version", 1)
        if type(version) is not int or version not in (1, 2):
            raise CheckpointError("unsupported portfolio checkpoint version")
        if version == 2 and state.get("configuration") != self._configuration():
            raise CheckpointError("portfolio search configuration changed")
        if version == 1 and self.reward_mode == "improvement_rate":
            raise CheckpointError("legacy checkpoint has no effort/scaling contract")
        n = len(self.specs)
        trials, rewards, elapsed = state.get("trials"), state.get("rewards"), state.get("elapsed")
        effort = state.get("worker_seconds", elapsed if version == 1 else None)
        recent, owners = state.get("recent"), state.get("owners", {})
        children = state.get("children")
        events, credited = state.get("feedback_events", 0), state.get("credited_events", 0)
        if (
            not isinstance(trials, list)
            or len(trials) != n
            or any(type(v) is not int or not 0 <= v < 2**63 for v in trials)
            or any(
                not isinstance(row, list) or len(row) != n or any(not _finite_number(v) or v < 0 for v in row)
                for row in (rewards, elapsed, effort)
            )
            or not isinstance(recent, list)
            or len(recent) > self.recent_limit
            or any(not isinstance(v, str) or not v for v in recent)
            or len(set(recent)) != len(recent)
            or not isinstance(owners, dict)
            or any(not isinstance(k, str) or type(v) is not int or not 0 <= v < n for k, v in owners.items())
            or set(owners) - set(recent)
            or not isinstance(children, list)
            or len(children) not in (0, n)
            or (not children and any(trials))
            or type(events) is not int
            or type(credited) is not int
            or not 0 <= credited <= events < 2**63
        ):
            raise CheckpointError("invalid portfolio accounting or child state")
        # Commit only after all outer state has passed validation. Children are
        # freshly constructed and transactionally restored on the first call.
        self.trials, self.rewards = list(trials), list(rewards)
        self.elapsed, self.worker_seconds = list(elapsed), list(effort)
        self.recent, self.owners = deque(recent, maxlen=self.recent_limit), dict(owners)
        self.feedback_events, self.credited_events = events, credited
        self.children = None
        self._pending = deepcopy(children) if children else None

    def _index(self, available):
        total = sum(self.trials) + 1

        def priority(i):
            if not self.trials[i]:
                return float("inf")
            value = self.rewards[i] / self.trials[i]
            if self.reward_mode == "improvement_rate":
                value /= max(self.effort_floor_s, self.worker_seconds[i] / self.trials[i])
            # Do not divide uncertainty by operator cost: otherwise a nearly
            # free, unproductive operator can monopolize exploration forever.
            return value + self.exploration * math.sqrt(math.log(total) / self.trials[i])

        return max(available, key=priority)

    def generate(self, ctx, budget):
        from .isolation import isolated_call

        if self.phase_scales is not None and len(self.phase_scales) != len(ctx.problem.objective.stages):
            raise ConfigurationError("phase_scales must match the objective's ordered phases")
        if self.children is None:
            children = [ctx.registry.create("generator", spec) for spec in self.specs]
            if self._pending is not None:
                for child, state in zip(children, self._pending):
                    if state is not None:
                        restore = getattr(child, "restore_state", None)
                        if not callable(restore):
                            raise CheckpointError("portfolio child cannot restore state")
                        restore(deepcopy(state))
            self.children, self._pending = children, None
        available = [i for i, child in enumerate(self.children) if not getattr(child, "exhausted", False)]
        if not available or budget.expired:
            return
        index = self._index(available)
        child, spec = self.children[index], self.specs[index]
        segment, active = time.monotonic(), 0.0
        seen = set(self.recent) | {p.id for p in ctx.bank}
        attempts = novel = 0
        batch = None
        try:
            isolated = spec.execution == "process" or (
                spec.execution == "auto" and not getattr(child, "cooperative", False)
            )
            if isolated:
                self.children[index], batch = isolated_call(child, ctx, budget, "generator")
            else:
                batch = child.generate(ctx, budget)
            iterator = iter(batch)
            while not budget.expired:
                try:
                    path = next(iterator)
                except StopIteration:
                    break
                attempts += 1
                paths = path.paths if isinstance(path, SolutionProposal) else (path,)
                if all(ctx.valid(candidate) for candidate in paths):
                    for candidate in paths:
                        if candidate.id not in seen:
                            novel += 1 / len(paths)
                            seen.add(candidate.id)
                            if len(self.recent) == self.recent_limit:
                                self.owners.pop(self.recent[0], None)
                            self.recent.append(candidate.id)
                            if self.reward_mode != "novelty":
                                self.owners[candidate.id] = index
                    active += time.monotonic() - segment
                    segment = None
                    yield path
                    segment = time.monotonic()
                # Retain an already-produced value even if its generation slice
                # just expired. The engine still enforces the original deadline.
                if budget.expired:
                    break
        finally:
            if segment is not None:
                active += time.monotonic() - segment
            cleanup = time.monotonic()
            try:
                close = getattr(batch, "close", None)
                if callable(close):
                    close()
            finally:
                active += time.monotonic() - cleanup
                self.trials[index] += 1
                if self.reward_mode == "novelty":
                    self.rewards[index] += novel / max(1, attempts)
                self.elapsed[index] += active
                # Charged allowance, not sampled OS process/thread CPU usage.
                self.worker_seconds[index] += active * budget.workers

    def observe_incumbent(self, feedback):
        if (
            not feedback.phase_values
            or (
                feedback.previous_phase_values
                and len(feedback.previous_phase_values) != len(feedback.phase_values)
            )
            or any(
                not _finite_number(v)
                for row in (feedback.phase_values, feedback.previous_phase_values)
                for v in row
            )
            or self.phase_scales is not None
            and len(self.phase_scales) != len(feedback.phase_values)
        ):
            raise ValidationError("invalid portfolio feedback phase values")
        self.feedback_events += 1
        if self.reward_mode != "novelty":
            gain = 1.0  # First independently feasible incumbent receives bootstrap credit.
            if feedback.previous_phase_values:
                for phase, (new, old) in enumerate(
                    zip(feedback.phase_values, feedback.previous_phase_values)
                ):
                    if abs(new - old) > 1e-8:
                        if new < old:
                            return
                        if self.reward_mode == "improvement_rate":
                            delta = new - old
                            gain = 1.0 / (1.0 + self.phase_scales[phase] / delta)
                        break
                else:
                    return
            new_ids = set(feedback.selected_ids) - set(feedback.previous_ids)
            contributors = {self.owners[key] for key in new_ids if key in self.owners}
            if contributors:
                self.credited_events += 1
                for index in contributors:
                    self.rewards[index] += gain / len(contributors)
        for child in self.children or ():
            observe = getattr(child, "observe_incumbent", None)
            if callable(observe):
                observe(feedback)

    @property
    def diagnostics(self):
        return {
            "reward_mode": self.reward_mode,
            "phase_scales": self.phase_scales,
            "trials": list(self.trials),
            "rewards": list(self.rewards),
            "elapsed_s": list(self.elapsed),
            "charged_worker_seconds": list(self.worker_seconds),
            "feedback_events": self.feedback_events,
            "credited_events": self.credited_events,
            "attribution_entries": len(self.owners),
            "strategies": [spec.name for spec in self.specs],
        }

    @property
    def exhausted(self):
        return self.children is not None and all(getattr(c, "exhausted", False) for c in self.children)
