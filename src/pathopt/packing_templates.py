"""Public BPPC/CBPP adapters with original-rule validation and pattern-bank solving."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from time import monotonic
from typing import Literal

from pydantic import Field, StrictInt, model_validator

from .budget import Budget
from .errors import BudgetExpired, UnsupportedFeature, ValidationError
from .models import SolveConfig, SolveResult, Spec, Status
from .packing import PackingModel

MAX_ITEMS = 10_000
MAX_EDGES = 1_000_000
MAX_BYTES = 64 * 1024 * 1024


class PackingInstance(Spec):
    """Original item weights/conflicts/colors, before any backend reformulation."""

    id: str = "packing_variant"
    family: Literal["bppc", "cbpp"]
    weights: tuple[StrictInt, ...] = Field(min_length=1, max_length=MAX_ITEMS)
    capacity: StrictInt = Field(gt=0, le=10**12)
    conflicts: tuple[tuple[StrictInt, StrictInt], ...] = ()
    colors: tuple[StrictInt, ...] = ()
    color_count: StrictInt = Field(default=0, ge=0)

    @model_validator(mode="after")
    def valid(self):
        n = len(self.weights)
        if any(w < 0 or w > self.capacity for w in self.weights):
            raise ValueError("item weights must fit the declared capacity")
        if len(self.conflicts) > MAX_EDGES or any(
            a == b or not 0 <= a < n or not 0 <= b < n for a, b in self.conflicts
        ):
            raise ValueError("invalid conflict endpoints/count")
        if self.family == "cbpp":
            if (
                self.conflicts
                or self.color_count < 1
                or len(self.colors) != n
                or any(not 0 <= c < self.color_count for c in self.colors)
            ):
                raise ValueError("CBPP requires one zero-based color per item and no conflict rows")
        elif self.colors or self.color_count:
            raise ValueError("BPPC does not declare colors")
        return self

    def evaluate(self, bins):
        """Check original weights, item coverage and rules without the vector encoding."""
        seen, used = set(), 0
        assignment = {}
        for b, items in enumerate(bins):
            row = list(items)
            used += bool(row)
            total, colors = 0, set()
            for i in row:
                if type(i) is not int or not 0 <= i < len(self.weights) or i in seen:
                    raise ValueError("invalid or duplicate item")
                seen.add(i)
                assignment[i] = b
                total += self.weights[i]
                if self.family == "cbpp":
                    color = self.colors[i]
                    if color in colors:
                        raise ValueError("two items of the same color share a bin")
                    colors.add(color)
            if total > self.capacity:
                raise ValueError("original bin weight capacity exceeded")
        if len(seen) != len(self.weights):
            raise ValueError("missing original items")
        if any(assignment[a] == assignment[b] for a, b in self.conflicts):
            raise ValueError("conflicting original items share a bin")
        return used

    def lower_bound(self):
        bound = max(
            1,
            (sum(self.weights) + self.capacity - 1) // self.capacity,
            sum(2 * w > self.capacity for w in self.weights),
        )
        if self.colors:
            bound = max(bound, max(Counter(self.colors).values()))
        return bound

    def to_model(self, budget=None):
        if self.family == "bppc":
            edges = tuple(sorted({(min(a, b), max(a, b)) for a, b in self.conflicts}))
            return PackingModel(
                id=self.id,
                sizes=tuple((w,) for w in self.weights),
                capacities=(self.capacity,),
                conflicts=edges,
            )
        # Unused and singleton colors need no resource dimension: coverage
        # already prevents duplicate items. Repeated colors use capacity one.
        used = sorted(c for c, count in Counter(self.colors).items() if count > 1)
        if len(self.weights) * (len(used) + 1) > 2_000_000:
            raise UnsupportedFeature("CBPP vector encoding exceeds two million resource cells")
        positions = {c: i for i, c in enumerate(used)}
        rows = []
        for w, c in zip(self.weights, self.colors):
            if budget is not None:
                budget.check()
            row = [w] + [0] * len(used)
            if c in positions:
                row[positions[c] + 1] = 1
            rows.append(tuple(row))
        return PackingModel(id=self.id, sizes=tuple(rows), capacities=(self.capacity,) + (1,) * len(used))

    def two_color_packing(self, budget=None):
        """Exact maximum-cardinality threshold matching for at most two used colors.

        Match the largest remaining left weight with the smallest right weight
        when possible. Otherwise that left item cannot match any right item.
        An exchange argument preserves an optimum after each matched pair.
        """
        used = sorted(set(self.colors))
        if self.family != "cbpp" or len(used) > 2:
            raise UnsupportedFeature("exact pair matching requires CBPP with at most two used colors")
        if budget is not None:
            budget.check()
        if len(used) == 1:
            return [[i] for i in range(len(self.weights))]
        left = sorted(
            (i for i, c in enumerate(self.colors) if c == used[0]), key=lambda i: (-self.weights[i], i)
        )
        right = sorted(
            (i for i, c in enumerate(self.colors) if c == used[1]), key=lambda i: (self.weights[i], i)
        )
        bins, cursor = [], 0
        for i in left:
            if budget is not None:
                budget.check()
            if cursor < len(right) and self.weights[i] + self.weights[right[cursor]] <= self.capacity:
                bins.append([i, right[cursor]])
                cursor += 1
            else:
                bins.append([i])
        bins.extend([j] for j in right[cursor:])
        self.evaluate(bins)
        return bins

    def solve(
        self,
        seconds=60,
        *,
        workers=8,
        seed=0,
        continuous=False,
        native=False,
        native_executable=None,
        initial=None,
        on_incumbent=None,
        pair_matching=True,
    ):
        started = monotonic()
        SolveConfig(
            time_limit_s=seconds,
            workers=workers,
            seed=seed,
            scheduler="asynchronous" if continuous else "checkpointed",
        )
        if any(type(flag) is not bool for flag in (pair_matching, native, continuous)):
            raise ValueError("pair_matching, native and continuous must be boolean")
        budget = Budget.seconds(seconds, workers)
        try:
            model = self.to_model(budget)
            budget.check()
        except BudgetExpired:
            return SolveResult(
                status=Status.NO_FEASIBLE_SOLUTION,
                elapsed_s=monotonic() - started,
                stop_reason="initialization_deadline",
            )
        if native and len(model.capacities) > 128:
            raise UnsupportedFeature("native packing supports at most 127 repeated colors plus weight")

        def checked(elapsed, paths, report):
            actual = self.evaluate(p.payload["items"] for p in paths)
            if report.raw.get("bins") != actual:
                raise ValidationError("original packing score disagrees with candidate-bank objective")
            if on_incumbent is not None:
                on_incumbent(monotonic() - started, paths, report)

        if pair_matching and self.family == "cbpp" and len(set(self.colors)) <= 2:
            from .engine import Optimizer
            from .registry import default_registry
            from .models import PluginSpec

            try:
                exact = self.two_color_packing(budget)
                target = self.evaluate(exact)
                if initial is not None and self.evaluate(initial) < target:
                    raise ValidationError("pair-matching certificate contradicts the supplied packing")
                registry = default_registry()
                problem, _ = model.problem(registry, exact)
                config = SolveConfig(
                    time_limit_s=max(1e-9, budget.remaining),
                    workers=workers,
                    seed=seed,
                    alpha=max(len(exact), 8 * len(exact)),
                    scheduler="asynchronous" if continuous else "checkpointed",
                    generators=(PluginSpec(name="packing_seed"),),
                    selector=PluginSpec(name="hypergraph"),
                )
                result = Optimizer(registry).solve(
                    problem,
                    config,
                    on_incumbent=checked,
                    full_budget=True,
                    stop_when=lambda elapsed, paths, report: (
                        report.raw.get("bins") == target
                        and self.evaluate(p.payload["items"] for p in paths) == target
                    ),
                )
            except BudgetExpired:
                return SolveResult(
                    status=Status.NO_FEASIBLE_SOLUTION,
                    elapsed_s=monotonic() - started,
                    stop_reason="initialization_deadline",
                )
            if result.selected:
                actual = self.evaluate(p.payload["items"] for p in result.selected)
                if (
                    actual != target
                    or result.objective is None
                    or result.objective.raw != {"bins": target}
                    or result.objective.value != -target
                ):
                    raise ValidationError("pair-matching original objective mismatch")
                if not result.errors and result.status == Status.FEASIBLE:
                    diagnostics = dict(result.diagnostics)
                    diagnostics["original_certificate"] = {
                        "backend": "exact_two_color_threshold_matching",
                        "bins": target,
                    }
                    return result.model_copy(
                        update={
                            "proof_scope": "global",
                            "bound": -float(target),
                            "phase_optimal": (True,),
                            "stop_reason": "global_bound",
                            "elapsed_s": monotonic() - started,
                            "diagnostics": diagnostics,
                        }
                    )
            return result.model_copy(update={"elapsed_s": monotonic() - started})

        result = model.solve(
            budget.remaining,
            workers=workers,
            seed=seed,
            continuous=continuous,
            native=native,
            native_executable=native_executable,
            initial=initial,
            on_incumbent=checked,
        )
        update = {"elapsed_s": monotonic() - started}
        if result.selected:
            actual = self.evaluate(p.payload["items"] for p in result.selected)
            if (
                result.objective is None
                or result.objective.raw.get("bins") != actual
                or result.objective.value != -actual
            ):
                raise ValidationError("original packing objective mismatch")
            if not result.errors and result.status == Status.FEASIBLE and actual == self.lower_bound():
                update.update(proof_scope="global", bound=-float(actual), phase_optimal=(True,))
        return result.model_copy(update=update)


def parse_packing_instance(text, family, *, id="packing_variant"):
    if family not in ("bppc", "cbpp"):
        raise ValueError("explicit BPPC or CBPP family required")
    rows = [line.split() for line in text.splitlines() if line.strip()]
    if not rows or len(rows[0]) != (2 if family == "bppc" else 3):
        raise ValueError("invalid packing variant header")
    header = [int(x) for x in rows[0]]
    n = header[0]
    if not 1 <= n <= MAX_ITEMS or len(rows) != n + 1:
        raise ValueError("invalid packing item count or trailing rows")
    if family == "cbpp":
        if any(len(row) != 2 for row in rows[1:]):
            raise ValueError("CBPP rows must contain weight and color")
        pairs = [tuple(map(int, row)) for row in rows[1:]]
        return PackingInstance(
            id=id,
            family=family,
            capacity=header[2],
            color_count=header[1],
            weights=tuple(p[0] for p in pairs),
            colors=tuple(p[1] for p in pairs),
        )
    weights, edges, seen = [0] * n, set(), set()
    memberships = 0
    for row in rows[1:]:
        if len(row) < 2:
            raise ValueError("BPPC rows require an identifier and weight")
        i, weight, *neighbors = map(int, row)
        if not 1 <= i <= n or i in seen:
            raise ValueError("BPPC identifiers must be a permutation of 1..n")
        seen.add(i)
        weights[i - 1] = weight
        memberships += len(neighbors)
        if memberships > 2 * MAX_EDGES:
            raise UnsupportedFeature("BPPC adjacency membership limit exceeded")
        for j in neighbors:
            if not 1 <= j <= n or j == i:
                raise ValueError("invalid BPPC conflict identifier")
            edges.add((min(i, j) - 1, max(i, j) - 1))
            if len(edges) > MAX_EDGES:
                raise UnsupportedFeature("BPPC conflict count limit exceeded")
    return PackingInstance(
        id=id, family=family, capacity=header[1], weights=tuple(weights), conflicts=tuple(sorted(edges))
    )


def read_packing_instance(path, family):
    path = Path(path)
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise UnsupportedFeature("packing input exceeds 64 MiB")
    return parse_packing_instance(data.decode("utf-8"), family, id=path.stem)


def read_conflict_packing(path):
    return read_packing_instance(path, "bppc")


def read_colored_packing(path):
    return read_packing_instance(path, "cbpp")


PACKING_VARIANTS = {
    "bin-packing-problem-with-conflicts-bppc": "bppc",
    "colored-bin-packing-problem-cbpp": "cbpp",
}
