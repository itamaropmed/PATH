"""Bounded, process-isolated parallel candidate generation with owned child state."""

from __future__ import annotations

import math
import random
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace

from .errors import CheckpointError, ConfigurationError, WorkerTimeout
from .isolation import isolated_call
from .models import PluginSpec
from .persistence import tuples


class ParallelGenerator:
    """Run a bounded wave of user plugins; aggregate workers never exceed the budget.

    Threads supervise spawned processes; user generator code never runs in the
    shared parent threads. The master validates every returned item independently.
    Even cooperative children are isolated here. Failures are reported after
    successful siblings' candidates have been yielded, preserving validated progress.
    """

    cooperative = True

    def __init__(
        self, strategies, max_parallel=None, min_wave_s=1.0, worker_weights=None, timeout_policy="error"
    ):
        self.specs = tuple(PluginSpec.model_validate(s) for s in strategies)
        if not self.specs or any(s.name in {"parallel", "portfolio"} for s in self.specs):
            raise ConfigurationError("parallel strategies must be nonempty leaf generators")
        if max_parallel is not None and (type(max_parallel) is not int or max_parallel < 1):
            raise ConfigurationError("max_parallel must be a positive integer")
        if not math.isfinite(min_wave_s) or min_wave_s <= 0:
            raise ConfigurationError("min_wave_s must be finite and positive")
        weights = tuple(worker_weights) if worker_weights is not None else (1,) * len(self.specs)
        if len(weights) != len(self.specs) or any(type(w) is not int or w < 1 for w in weights):
            raise ConfigurationError("worker_weights need one positive integer per strategy")
        self.weights = weights
        self.min_wave_s = min_wave_s
        if timeout_policy not in {"error", "continue"}:
            raise ConfigurationError("timeout_policy must be error or continue")
        self.timeout_policy = timeout_policy
        self.timeouts = [0] * len(self.specs)
        self.max_parallel = max_parallel or len(self.specs)
        self.children = None
        self.random = []
        self.cursor = 0
        self.pending = None

    def checkpoint_state(self):
        states = []
        for child in self.children or ():
            dump = getattr(child, "checkpoint_state", None)
            if dump is None and not getattr(child, "stateless", False):
                raise CheckpointError("parallel child requires checkpoint state or stateless declaration")
            states.append(dump() if dump else None)
        return {
            "states": states,
            "random": [r.getstate() for r in self.random],
            "cursor": self.cursor,
            "timeouts": self.timeouts,
        }

    def restore_state(self, state):
        if state["states"] and len(state["states"]) != len(self.specs):
            raise CheckpointError("parallel strategy count changed")
        if len(state["random"]) != len(state["states"]):
            raise CheckpointError("parallel random-state count mismatch")
        self.pending = state
        self.cursor = state["cursor"]
        self.timeouts = list(state.get("timeouts", [0] * len(self.specs)))
        if len(self.timeouts) != len(self.specs):
            raise CheckpointError("parallel timeout-state count mismatch")

    def _initialize(self, ctx):
        if self.children is not None:
            return
        self.children = [ctx.registry.create("generator", s) for s in self.specs]
        restoring = self.pending is not None and bool(self.pending["states"])
        self.random = (
            [random.Random(0) for _ in self.specs]
            if restoring
            else [random.Random(ctx.rng.getrandbits(64)) for _ in self.specs]
        )
        if self.pending and self.pending["states"]:
            for child, rng, state, saved_rng in zip(
                self.children, self.random, self.pending["states"], self.pending["random"]
            ):
                rng.setstate(tuples(saved_rng))
                if state is not None:
                    restore = getattr(child, "restore_state", None)
                    if not callable(restore):
                        raise CheckpointError("parallel child cannot restore its state")
                    restore(state)
        self.pending = None

    def generate(self, ctx, budget):
        if budget.remaining < self.min_wave_s:
            return
        self._initialize(ctx)
        available = [i for i, child in enumerate(self.children) if not getattr(child, "exhausted", False)]
        if not available or budget.expired:
            return
        count = min(len(available), self.max_parallel, budget.workers)
        offset = self.cursor % len(available)
        chosen = (available[offset:] + available[:offset])[:count]
        self.cursor += count
        allocation = [1] * count
        total_weight = sum(self.weights[i] for i in chosen)
        for _ in range(budget.workers - count):
            slot = max(
                range(count),
                key=lambda k: budget.workers * self.weights[chosen[k]] / total_weight - allocation[k],
            )
            allocation[slot] += 1
        # Keep time for IPC and candidate validation. Process startup is charged.
        seconds = budget.remaining * 0.8
        failures = []
        with ThreadPoolExecutor(max_workers=count) as executor:
            futures = {}
            for slot, index in enumerate(chosen):
                child_budget = budget.child(seconds)
                child_budget.workers = allocation[slot]
                context = replace(ctx, rng=self.random[index])
                future = executor.submit(
                    isolated_call, self.children[index], context, child_budget, "generator"
                )
                futures[future] = index
            for future in as_completed(futures):
                index = futures[future]
                try:
                    self.children[index], batch = future.result()
                except WorkerTimeout as exc:
                    self.timeouts[index] += 1
                    if self.timeout_policy == "error":
                        failures.append(f"{self.specs[index].name}: {exc}")
                    continue
                except (RuntimeError, ConfigurationError) as exc:
                    failures.append(f"{self.specs[index].name}: {exc}")
                    continue
                for item in batch:
                    if budget.expired:
                        return
                    yield item
        if failures and not budget.expired:
            raise RuntimeError("parallel generation failed: " + "; ".join(failures))

    @property
    def diagnostics(self):
        return {
            "worker_timeouts": sum(self.timeouts),
            "timeout_policy": self.timeout_policy,
            "strategies": [
                {
                    "name": spec.name,
                    "timeouts": count,
                    **(
                        {"search": getattr(self.children[index], "diagnostics", {})}
                        if self.children is not None
                        else {}
                    ),
                }
                for index, (spec, count) in enumerate(zip(self.specs, self.timeouts))
            ],
        }

    @property
    def exhausted(self):
        return self.children is not None and all(getattr(c, "exhausted", False) for c in self.children)
