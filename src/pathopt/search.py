"""Reusable operator-based searches; domains still own construction, mutation and repair."""

from __future__ import annotations

import math
import time
from collections import Counter, defaultdict, deque

from .errors import CheckpointError, ConfigurationError, UnsupportedFeature
from .models import PathCandidate, PluginSpec, SolutionProposal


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
    """UCB allocation using candidate novelty or validated-incumbent credit; weights stay fixed."""

    cooperative = True

    def __init__(self, strategies=None, exploration=1.0, recent_limit=4096, reward_mode="novelty"):
        if (
            not math.isfinite(exploration)
            or exploration < 0
            or type(recent_limit) is not int
            or recent_limit < 1
        ):
            raise ConfigurationError("invalid portfolio configuration")
        if reward_mode not in ("novelty", "incumbent"):
            raise ConfigurationError("reward_mode must be novelty or incumbent")
        self.reward_mode = reward_mode
        self.owners = {}
        self.feedback_events = 0
        self.credited_events = 0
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
        self.recent = deque(maxlen=recent_limit)
        self._pending = None

    def checkpoint_state(self):
        states = []
        for child in self.children or ():
            dump = getattr(child, "checkpoint_state", None)
            if dump is None and not getattr(child, "stateless", False):
                raise CheckpointError("portfolio child needs checkpoint state or stateless declaration")
            states.append(dump() if dump else None)
        return {
            "reward_mode": self.reward_mode,
            "owners": dict(self.owners),
            "feedback_events": self.feedback_events,
            "credited_events": self.credited_events,
            "trials": list(self.trials),
            "rewards": list(self.rewards),
            "elapsed": list(self.elapsed),
            "recent": list(self.recent),
            "children": states,
        }

    def restore_state(self, state):
        if state.get("reward_mode", "novelty") != self.reward_mode:
            raise CheckpointError("portfolio reward policy changed")
        if len(state["trials"]) != len(self.specs):
            raise CheckpointError("portfolio strategy count changed")
        self.trials, self.rewards = list(state["trials"]), list(state["rewards"])
        self.elapsed, self.recent = list(state["elapsed"]), deque(state["recent"], maxlen=self.recent_limit)
        self.owners = dict(state.get("owners", {}))
        if any(type(i) is not int or not 0 <= i < len(self.specs) for i in self.owners.values()):
            raise CheckpointError("invalid portfolio attribution state")
        if set(self.owners) - set(self.recent):
            raise CheckpointError("portfolio attribution exceeds bounded history")
        self.feedback_events = state.get("feedback_events", 0)
        self.credited_events = state.get("credited_events", 0)
        self._pending = state["children"]

    def generate(self, ctx, budget):
        from .isolation import isolated_call

        if self.children is None:
            self.children = [ctx.registry.create("generator", spec) for spec in self.specs]
            if self._pending is not None:
                if len(self._pending) != len(self.children):
                    raise CheckpointError("portfolio child-state count mismatch")
                for child, state in zip(self.children, self._pending):
                    if state is not None:
                        restore = getattr(child, "restore_state", None)
                        if not callable(restore):
                            raise CheckpointError("portfolio child cannot restore state")
                        restore(state)
                self._pending = None
        available = [i for i, child in enumerate(self.children) if not getattr(child, "exhausted", False)]
        if not available or budget.expired:
            return
        total = sum(self.trials) + 1
        index = max(
            available,
            key=lambda i: (
                float("inf")
                if not self.trials[i]
                else self.rewards[i] / self.trials[i]
                + self.exploration * math.sqrt(math.log(total) / self.trials[i])
            ),
        )
        child, spec = self.children[index], self.specs[index]
        started = time.monotonic()
        seen = set(self.recent) | {p.id for p in ctx.bank}
        attempts = novel = 0
        isolated = spec.execution == "process" or (
            spec.execution == "auto" and not getattr(child, "cooperative", False)
        )
        if isolated:
            self.children[index], batch = isolated_call(child, ctx, budget, "generator")
        else:
            batch = child.generate(ctx, budget)
        for path in batch:
            if budget.expired:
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
                        if self.reward_mode == "incumbent":
                            self.owners[candidate.id] = index
                yield path
        self.trials[index] += 1
        if self.reward_mode == "novelty":
            self.rewards[index] += novel / max(1, attempts)
        self.elapsed[index] += time.monotonic() - started

    def observe_incumbent(self, feedback):
        """Split unit credit across origins of newly selected candidates, without changing KPIs."""
        self.feedback_events += 1
        if self.reward_mode == "incumbent":
            if feedback.previous_phase_values:
                # Match evaluation.better: tiny numerical differences do not change phase priority.
                for new, old in zip(feedback.phase_values, feedback.previous_phase_values):
                    if abs(new - old) > 1e-8:
                        if new < old:
                            return
                        break
                else:
                    return
            new_ids = set(feedback.selected_ids) - set(feedback.previous_ids)
            contributors = {self.owners[key] for key in new_ids if key in self.owners}
            if contributors:
                self.credited_events += 1
                for index in contributors:
                    self.rewards[index] += 1.0 / len(contributors)
        for child in self.children or ():
            observe = getattr(child, "observe_incumbent", None)
            if callable(observe):
                observe(feedback)

    @property
    def diagnostics(self):
        return {
            "reward_mode": self.reward_mode,
            "trials": list(self.trials),
            "rewards": list(self.rewards),
            "elapsed_s": list(self.elapsed),
            "feedback_events": self.feedback_events,
            "credited_events": self.credited_events,
            "attribution_entries": len(self.owners),
            "strategies": [spec.name for spec in self.specs],
        }

    @property
    def exhausted(self):
        return self.children is not None and all(getattr(c, "exhausted", False) for c in self.children)
