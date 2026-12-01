from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path


@dataclass
class Advertising:
    n: int
    m: int
    values: list[int]
    probability: list[list[float]]
    family: str = "advertising"

    def evaluate(self, choices):
        if len(choices) != self.n or any(type(a) is not int or not 0 <= a < self.m for a in choices):
            raise ValueError("each slot must have exactly one valid ad")
        survival = [1.0] * self.m
        for s, a in enumerate(choices):
            survival[a] *= 1 - self.probability[s][a]
        return sum(v * (1 - q) for v, q in zip(self.values, survival))


@dataclass
class Aircraft:
    n: int
    earliest: list[int]
    target: list[int]
    latest: list[int]
    early: list[int]
    late: list[int]
    separation: list[list[int]]
    scale: int
    family: str = "aircraft"

    def evaluate(self, times):
        if len(times) != self.n or any(
            type(t) is not int or not a <= t <= b for t, a, b in zip(times, self.earliest, self.latest)
        ):
            raise ValueError("invalid landing window")
        order = sorted(range(self.n), key=lambda i: (times[i], i))
        for pos, j in enumerate(order):
            for i in order[:pos]:
                if times[j] < times[i] + self.separation[i][j]:
                    raise ValueError("all-predecessor separation violated")
        return (
            sum(
                e * max(0, target - t) + l * max(0, t - target)
                for t, target, e, l in zip(times, self.target, self.early, self.late)
            )
            / self.scale
        )


@dataclass
class Batch:
    n: int
    m: int
    capacities: list[int]
    types: list[int]
    resource: list[int]
    duration: list[int]
    successors: list[list[int]]
    family: str = "batch"

    def evaluate(self, paths):
        if len(paths) != self.m:
            raise ValueError("missing resource path")
        groups = []
        by_task = {}
        edges = []
        for resource, batches in enumerate(paths):
            previous = None
            for batch in batches:
                if not batch or len(batch) > self.capacities[resource]:
                    raise ValueError("invalid batch size")
                signature = {(self.resource[t], self.types[t], self.duration[t]) for t in batch}
                if len(signature) != 1 or next(iter(signature))[0] != resource:
                    raise ValueError("batch tasks must share resource, type AND duration")
                idx = len(groups)
                groups.append(tuple(batch))
                if previous is not None:
                    edges.append((previous, idx))
                previous = idx
                for task in batch:
                    if not 0 <= task < self.n or task in by_task:
                        raise ValueError("duplicate or invalid task")
                    by_task[task] = idx
        if set(by_task) != set(range(self.n)):
            raise ValueError("not every task is covered")
        for i, successors in enumerate(self.successors):
            edges.extend((by_task[i], by_task[j]) for j in successors)
        edges = set(edges)
        incoming = [0] * len(groups)
        adjacency = [[] for _ in groups]
        for a, b in edges:
            if a == b:
                raise ValueError("precedence inside one simultaneous batch")
            adjacency[a].append(b)
            incoming[b] += 1
        ready = [i for i, k in enumerate(incoming) if k == 0]
        starts = [0] * len(groups)
        visited = 0
        for i in ready:
            visited += 1
            finish = starts[i] + self.duration[groups[i][0]]
            for j in adjacency[i]:
                starts[j] = max(starts[j], finish)
                incoming[j] -= 1
                if incoming[j] == 0:
                    ready.append(j)
        if visited != len(groups):
            raise ValueError("resource/precedence cycle")
        return max((starts[i] + self.duration[g[0]] for i, g in enumerate(groups)), default=0)


def load(path, *, family=None):
    path = Path(path)
    if family not in (None, "advertising", "aircraft", "batch"):
        raise ValueError("unknown explicit dataset family")
    tokens = path.read_text().split()
    if family == "advertising" or family is None and path.name.startswith("ad_campaign"):
        n, m = map(int, tokens[:2])
        values = list(map(int, tokens[2 : 2 + m]))
        p = [[None] * m for _ in range(n)]
        tail = tokens[2 + m :]
        if len(tail) % 3:
            raise ValueError("incomplete probability record")
        for off in range(0, len(tail), 3):
            s, a = int(tail[off]), int(tail[off + 1])
            q = float(tail[off + 2])
            if not (0 <= s < n and 0 <= a < m and 0 <= q <= 1 and math.isfinite(q)) or p[s][a] is not None:
                raise ValueError("invalid/duplicate probability")
            p[s][a] = q
        if any(q is None for row in p for q in row):
            raise ValueError("probability matrix incomplete")
        return Advertising(n, m, values, p)
    if family == "aircraft" or family is None and path.name.startswith("airland"):
        n = int(tokens[0])
        off = 2
        earliest = []
        target = []
        latest = []
        early = []
        late = []
        sep = []
        for _ in range(n):
            _, a, t, b = map(int, tokens[off : off + 4])
            earliest.append(a)
            target.append(t)
            latest.append(b)
            early.append(Fraction(Decimal(tokens[off + 4])))
            late.append(Fraction(Decimal(tokens[off + 5])))
            sep.append(list(map(int, tokens[off + 6 : off + 6 + n])))
            off += n + 6
        if off != len(tokens):
            raise ValueError("trailing aircraft data")
        scale = math.lcm(*(x.denominator for x in early + late))
        if any(a > t or t > b for a, t, b in zip(earliest, target, latest)):
            raise ValueError("bad landing window")
        return Aircraft(
            n,
            earliest,
            target,
            latest,
            [int(x * scale) for x in early],
            [int(x * scale) for x in late],
            sep,
            scale,
        )
    lines = [line.split() for line in path.read_text().splitlines() if line.strip()]
    n, m = map(int, lines[0])
    capacities = list(map(int, lines[1]))
    if len(capacities) != m or len(lines) != n + 2:
        raise ValueError("bad batch header")
    types = []
    resource = []
    duration = []
    successors = []
    for row in lines[2:]:
        k, r, d, count, *succ = map(int, row)
        if len(succ) != count or not 0 <= r < m or d <= 0 or any(not 0 <= j < n for j in succ):
            raise ValueError("bad batch record")
        types.append(k)
        resource.append(r)
        duration.append(d)
        successors.append(succ)
    return Batch(n, m, capacities, types, resource, duration, successors)


def discover(directory):
    """Only actual instance files; ignore OS metadata sidecars in transferred archives."""
    root = Path(directory)
    return sorted(
        p
        for pattern in ("advertising_campaign/*.txt", "aircraft_landing/*.txt", "batch_scheduling/*.nfb")
        for p in root.glob(pattern)
        if not p.name.startswith(".")
    )
