"""Permutation flow-shop insertion search, admitted through the normal path bank."""

from __future__ import annotations

import itertools
import math

from .errors import BudgetExpired
from .models import SolutionProposal


def flow_structure(data):
    groups = data.permutation_groups
    if (
        not groups
        or data.horizon_limit is not None
        or data.budgets
        or any(t.release or t.latest_end is not None or len(t.modes) != 1 for t in data.tasks)
    ):
        return None
    flat = [name for group in groups for name in group]
    if len(flat) != len(data.tasks) or len(set(flat)) != len(flat):
        return None
    positions = {t.id: i for i, t in enumerate(data.tasks)}
    resources = []
    for group in groups:
        demands = [data.tasks[positions[name]].modes[0].demands for name in group]
        first = demands[0]
        if len(first) != 1 or next(iter(first.values())) != 1 or any(d != first for d in demands):
            return None
        resources.append(next(iter(first)))
    if len(set(resources)) != len(groups) or data.capacities != dict.fromkeys(resources, 1):
        return None
    edges = {(a[j], b[j]) for a, b in itertools.pairwise(groups) for j in range(len(a))}
    if set(data.precedence) != edges:
        return None
    indices = [[positions[group[j]] for group in groups] for j in range(len(groups[0]))]
    times = [[data.tasks[i].modes[0].duration for i in row] for row in indices]
    return indices, times


def completion(times, order):
    last = [0] * len(times[0])
    for j in order:
        previous = 0
        for k, duration in enumerate(times[j]):
            last[k] = max(last[k], previous) + duration
            previous = last[k]
    return last[-1]


def flow_points(data, structure, order):
    indices, times = structure
    if sorted(order) != list(range(len(indices))):
        raise ValueError("flow permutation must cover every job exactly once")
    points = [None] * len(data.tasks)
    last = [0] * len(times[0])
    for j in order:
        previous = 0
        for k, duration in enumerate(times[j]):
            start = max(last[k], previous)
            points[indices[j][k]] = (0, start)
            last[k] = start + duration
            previous = last[k]
    data.evaluate(points)
    return points


def insertion_scores(times, partial, job, budget):
    """Evaluate all insertion positions in O(jobs * machines) using prefix/suffix labels."""
    count, machines = len(partial), len(times[0])
    head = [[0] * machines for _ in range(count + 1)]
    tail = [[0] * (machines + 1) for _ in range(count + 1)]
    for i, task in enumerate(partial):
        budget.check()
        for k in range(machines):
            head[i + 1][k] = max(head[i][k], head[i + 1][k - 1] if k else 0) + times[task][k]
    for i in range(count - 1, -1, -1):
        budget.check()
        for k in range(machines - 1, -1, -1):
            tail[i][k] = max(tail[i + 1][k], tail[i][k + 1]) + times[partial[i]][k]
    scores = []
    for position in range(count + 1):
        budget.check()
        end, score = 0, 0
        for k, duration in enumerate(times[job]):
            end = max(head[position][k], end) + duration
            score = max(score, end + tail[position][k])
        scores.append(score)
    return scores


def insert_best(times, partial, job, budget):
    scores = insertion_scores(times, partial, job, budget)
    position = min(range(len(scores)), key=scores.__getitem__)
    return partial[:position] + [job] + partial[position:]


class FlowInsertionGenerator:
    cooperative = True

    def __init__(self):
        self.round = 0

    def checkpoint_state(self):
        return {"round": self.round}

    def restore_state(self, state):
        self.round = state["round"]

    def generate(self, ctx, budget):
        data = ctx.adapter.data
        structure = flow_structure(data)
        if structure is None:
            return
        indices, times = structure
        self.round += 1
        try:
            if self.round > 1 and ctx.incumbent and all(times[j][0] > 0 for j in range(len(times))):
                points = ctx.adapter.reconstruct(ctx.problem, ctx.incumbent)
                order = sorted(range(len(times)), key=lambda j: points[indices[j][0]][1])
            else:
                order = []
                for job in sorted(range(len(times)), key=lambda j: (-sum(times[j]), j)):
                    order = insert_best(times, order, job, budget)
            score = completion(times, order)
            best_reported = score
            yield SolutionProposal(paths=ctx.adapter.split(flow_points(data, structure, order)))
            while not budget.expired:
                count = min(len(order), ctx.rng.randint(2, 5))
                removed = ctx.rng.sample(order, count)
                trial = [j for j in order if j not in removed]
                for job in removed:
                    trial = insert_best(times, trial, job, budget)
                value = completion(times, trial)
                if value < best_reported:
                    best_reported = value
                    yield SolutionProposal(paths=ctx.adapter.split(flow_points(data, structure, trial)))
                # Allow bounded uphill exploration; the validated incumbent is retained by the engine.
                temperature = max(1.0, 0.005 * best_reported)
                if value <= score or ctx.rng.random() < math.exp((score - value) / temperature):
                    order, score = trial, value
        except BudgetExpired:
            return
