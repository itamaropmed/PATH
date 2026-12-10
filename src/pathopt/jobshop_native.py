"""Optional fixed-machine critical-path search feeding the ordinary PATH bank/master."""

from __future__ import annotations

import heapq
import itertools
import math
import os
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .budget import Budget
from .errors import BudgetExpired, CheckpointError, ConfigurationError, UnsupportedFeature, ValidationError
from .models import SolutionProposal
from .native_process import json_request


def executable_path(executable=None):
    value = executable or os.environ.get("PATHOPT_JOBSHOP_BIN") or shutil.which("pathopt-jobshop")
    if not value or not Path(value).is_file():
        raise ConfigurationError("build pathopt-jobshop and set PATHOPT_JOBSHOP_BIN or native_executable")
    return str(value)


def structure(data):
    if (
        len(data.tasks) > 10000
        or data.budgets
        or data.permutation_groups
        or any(v != 1 for v in data.capacities.values())
    ):
        raise UnsupportedFeature(
            "native job-shop search requires fixed unary machines without extra variants"
        )
    resources = tuple(data.capacities)
    owners = []
    for task in data.tasks:
        if len(task.modes) != 1 or task.release or task.latest_end is not None:
            raise UnsupportedFeature("native job-shop search requires one mode, no releases or deadlines")
        mode = task.modes[0]
        active = [(r, d) for r, d in mode.demands.items() if d]
        if mode.duration <= 0 or mode.consumption or len(active) != 1 or active[0][1] != 1:
            raise UnsupportedFeature("each operation must have positive duration and use one unary machine")
        owners.append(resources.index(active[0][0]))
    return resources, owners


def lower_bound(data):
    """Original fixed-machine makespan bound, independent of any candidate bank."""
    resources, owners = structure(data)
    predecessors, _, order = data.indexed()
    ends = [0] * len(data.tasks)
    load = [0] * len(resources)
    for i in order:
        duration = data.tasks[i].modes[0].duration
        ends[i] = duration + max((ends[j] for j in predecessors[i]), default=0)
        load[owners[i]] += duration
    return max(max(ends, default=0), max(load, default=0))


def decode_orders(data, orders, budget=None):
    resources, owners = structure(data)
    n = len(data.tasks)
    if len(orders) != len(resources):
        raise ValidationError("wrong number of machine sequences")
    flat = [i for row in orders for i in row]
    if any(type(i) is not int for i in flat) or sorted(flat) != list(range(n)):
        raise ValidationError("machine sequences must partition all operations")
    if any(owners[i] != machine for machine, row in enumerate(orders) for i in row):
        raise ValidationError("native search changed an operation's fixed machine")
    _, successors, _ = data.indexed()
    successors = [list(row) for row in successors]
    for row in orders:
        for a, b in itertools.pairwise(row):
            successors[a].append(b)
    degree = [0] * n
    for row in successors:
        for j in row:
            degree[j] += 1
    ready = [i for i, d in enumerate(degree) if not d]
    heapq.heapify(ready)
    starts = [0] * n
    count = 0
    while ready:
        if budget is not None:
            budget.check()
        i = heapq.heappop(ready)
        count += 1
        end = starts[i] + data.tasks[i].modes[0].duration
        for j in successors[i]:
            starts[j] = max(starts[j], end)
            degree[j] -= 1
            if degree[j] == 0:
                heapq.heappush(ready, j)
    if count != n:
        raise ValidationError("native machine sequences introduce a cycle")
    points = [(0, t) for t in starts]
    data.evaluate(points)
    return points


def native_jobshop(data, warm, budget, seed, *, executable=None, policy="adjacent"):
    if policy not in ("adjacent", "critical_blocks", "critical_boundary"):
        raise ConfigurationError("unknown native job-shop search policy")
    resources, owners = structure(data)
    previous = data.evaluate(warm)
    orders = [[] for _ in resources]
    for i in sorted(range(len(warm)), key=lambda i: (warm[i][1], i)):
        orders[owners[i]].append(i)
    positions = {t.id: i for i, t in enumerate(data.tasks)}
    response = json_request(
        executable_path(executable),
        {
            "durations": [t.modes[0].duration for t in data.tasks],
            "precedence": [[positions[a], positions[b]] for a, b in data.precedence],
            "orders": orders,
            "seed": seed,
            **({"policy": policy} if policy != "adjacent" else {}),
            "time_limit_ms": max(0, int((budget.remaining * 0.75 - 0.02) * 1000)),
        },
        budget,
    )
    try:
        if response["schema_version"] != 1 or not response["improvements"]:
            raise ValidationError("incompatible native job-shop response")
        best = warm
        for event in response["improvements"]:
            budget.check()
            points = decode_orders(data, event["orders"], budget)
            value = data.evaluate(points)
            if type(event["objective"]) is not int or value != event["objective"] or value > previous:
                raise ValidationError("native job-shop score disagrees with independent validation")
            previous, best = value, points
        if type(response["iterations"]) is not int or response["iterations"] < 0:
            raise ValidationError("invalid native iteration count")
        return best, response["iterations"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError("malformed native job-shop response") from exc


class JobShopNativeGenerator:
    cooperative = True

    def __init__(self, executable=None, warmup_seconds=0.2, policy="adjacent"):
        if (
            type(warmup_seconds) not in (int, float)
            or not math.isfinite(warmup_seconds)
            or warmup_seconds <= 0
        ):
            raise ConfigurationError("warmup_seconds must be finite and positive")
        if policy not in ("adjacent", "critical_blocks", "critical_boundary"):
            raise ConfigurationError("unknown native job-shop search policy")
        self.policy = policy
        self.executable = executable_path(executable)
        self.warmup_seconds = warmup_seconds
        self.round = self.iterations = 0

    def checkpoint_state(self):
        return {
            "round": self.round,
            "iterations": self.iterations,
            "warmup_seconds": self.warmup_seconds,
            "policy": self.policy,
        }

    def restore_state(self, state):
        if (
            state.get("policy", "adjacent") != self.policy
            or state.get("warmup_seconds") != self.warmup_seconds
            or any(type(state.get(k)) is not int or state[k] < 0 for k in ("round", "iterations"))
        ):
            raise CheckpointError("invalid native job-shop checkpoint or changed policy")
        self.round, self.iterations = state["round"], state["iterations"]

    @property
    def diagnostics(self):
        return {"rounds": self.round, "native_iterations": self.iterations, "policy": self.policy}

    def generate(self, ctx, budget):
        adapter = ctx.adapter
        data = adapter.data
        structure(data)  # Refuse variants before launching any worker.
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else data.construct(budget)
        if warm is None:
            return
        best = data.evaluate(warm)
        yield SolutionProposal(paths=adapter.split(warm))
        self.round += 1
        seconds = self.warmup_seconds if self.round == 1 else budget.remaining * 0.8
        work = budget.child(seconds)
        # Each subprocess is single-threaded; total concurrency stays within the supplied allowance.
        with ThreadPoolExecutor(max_workers=work.workers) as pool:
            futures = [
                pool.submit(
                    native_jobshop,
                    data,
                    warm,
                    Budget(work.deadline, 1, work.cancelled),
                    ctx.rng.getrandbits(64),
                    executable=self.executable,
                    **({"policy": self.policy} if self.policy != "adjacent" else {}),
                )
                for _ in range(work.workers)
            ]
            for future in as_completed(futures):
                try:
                    points, iterations = future.result()
                except BudgetExpired:
                    continue
                self.iterations += iterations
                value = data.evaluate(points)
                if value < best:
                    best = value
                    yield SolutionProposal(paths=adapter.split(points))
