"""Optional Rust restricted-bank selector. Python modeling API stays backend-independent."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from fractions import Fraction

from .constraints import Capacity, Coverage, Incompatible, Precedence
from .errors import ConfigurationError, UnsupportedFeature, ValidationError
from .evaluation import evaluate, validate_capabilities, validate_selection
from .models import SelectionResult


class RustCompilation:
    """Open encoding hook: custom hard plugins implement encode_rust(compilation, spec)."""

    def __init__(self, paths):
        self.paths = paths
        self.rows = []
        self.bounds = []
        self.conflicts = set()

    def add_row(self, coefficients, minimum=0, maximum=2**64 - 1):
        values = list(coefficients)
        if len(values) != len(self.paths) or any(type(v) is not int or not 0 <= v < 2**64 for v in values):
            raise ConfigurationError("Rust rows require one nonnegative u64 coefficient per path")
        if type(minimum) is not int or type(maximum) is not int or not 0 <= minimum <= maximum < 2**64:
            raise ConfigurationError("Rust row bounds require 0 <= minimum <= maximum <= u64::MAX")
        self.rows.append(values)
        self.bounds.append({"minimum": minimum, "maximum": maximum})

    def add_conflict(self, left, right):
        if left == right or not 0 <= left < len(self.paths) or not 0 <= right < len(self.paths):
            raise ConfigurationError("invalid Rust conflict indices")
        self.conflicts.add(tuple(sorted((left, right))))


class RustSelector:
    cooperative = True

    def __init__(self, executable=None, node_limit=5_000_000, max_coefficient_scale=1_000_000):
        self.executable = executable
        self._diagnostics = {}
        self.node_limit = node_limit
        self.max_coefficient_scale = max_coefficient_scale
        if type(node_limit) is not int or not 0 < node_limit < 2**64:
            raise ConfigurationError("node_limit must be a positive u64")

    @property
    def diagnostics(self):
        return dict(self._diagnostics)

    def validate_capabilities(self, problem, registry):
        validate_capabilities(problem, registry)
        priced = {k for s in problem.objective.stages for k, v in s.weights.items() if v}
        if any(k.scope == "global" and k.id in priced for k in problem.objective.kpis):
            raise UnsupportedFeature(
                "Rust v1 supports path-additive objectives; global KPIs need another backend"
            )
        for spec in problem.constraints:
            plugin = registry.get("constraint", spec.plugin)
            if spec.kind != "hard":
                raise UnsupportedFeature(
                    "Rust v1 requires explicit hard constraints; soft constraints need another backend"
                )
            if spec.scope == "path":
                continue
            if type(plugin) is Capacity and spec.parameters.get("activations"):
                raise UnsupportedFeature("Rust v1 has no conditional activation encoding")
            if type(plugin) not in (Capacity, Coverage, Incompatible, Precedence) and not callable(
                getattr(plugin, "encode_rust", None)
            ):
                raise UnsupportedFeature(f"constraint {spec.id} has no Rust encoding")

    def solve(self, context, bank, budget, warm_start=()):
        self._diagnostics = {}
        self.validate_capabilities(context.problem, context.registry)
        budget.check()
        executable = self.executable or os.environ.get("PATHOPT_RUST_BIN") or shutil.which("pathopt-core")
        if not executable:
            raise ConfigurationError(
                "Rust backend is not installed; build native/pathopt-core and set PATHOPT_RUST_BIN"
            )
        problem = context.problem
        paths = []
        for p in bank:
            budget.check()
            if not any(
                context.registry.get("constraint", s.plugin).violation(problem, (p,), s)
                for s in problem.constraints
                if s.scope == "path"
            ):
                paths.append(p)
        c = RustCompilation(paths)
        for spec in problem.constraints:
            budget.check()
            if spec.scope == "path":
                continue
            plugin, parameters = context.registry.get("constraint", spec.plugin), spec.parameters
            if type(plugin) is Capacity:
                c.add_row([p.usage.get(parameters["key"], 0) for p in paths], maximum=parameters["capacity"])
            elif type(plugin) is Coverage:
                c.add_row(
                    [int(parameters["task"] in p.tasks) for p in paths],
                    parameters.get("minimum", 1),
                    parameters.get("maximum", 1),
                )
            elif type(plugin) is Incompatible:
                tasks = set(parameters["tasks"])
                c.add_row([len(tasks.intersection(p.tasks)) for p in paths], maximum=1)
            elif type(plugin) is Precedence:
                for i, p in enumerate(paths):
                    budget.check()
                    for j, q in enumerate(paths):
                        if (
                            parameters["before"] in p.tasks
                            and parameters["after"] in q.tasks
                            and p.payload["end"] > q.payload["start"]
                        ):
                            if i == j:
                                c.add_row([int(k == i) for k in range(len(paths))], maximum=0)
                            else:
                                c.add_conflict(i, j)
            else:
                plugin.encode_rust(c, spec)
        scores = [[] for _ in paths]
        scales = []
        for stage in problem.objective.stages:
            values = [
                sum(
                    (1 if k.role == "gain" else -1)
                    * Fraction(str(stage.weights.get(k.id, 0)))
                    * Fraction(str(p.metrics[k.id]))
                    / Fraction(str(k.scale))
                    for k in problem.objective.kpis
                    if k.scope == "path" and k.role != "report"
                )
                for p in paths
            ]
            scale = math.lcm(*(v.denominator for v in values)) if values else 1
            if scale > self.max_coefficient_scale:
                raise ConfigurationError(
                    "objective precision exceeds exact Rust integer scale; no implicit rounding"
                )
            for column, value in zip(scores, values):
                n = int(value * scale)
                if abs(n) * len(problem.partitions) > 2**63 - 1:
                    raise ConfigurationError("Rust objective exceeds signed integer envelope")
                column.append(n)
            scales.append(scale)
        positions = {p.id: i for i, p in enumerate(paths)}
        if len(positions) != len(paths):
            raise ConfigurationError("Rust bank contains duplicate candidate IDs")
        if warm_start and (
            any(p.id not in positions for p in warm_start)
            or validate_selection(problem, warm_start, context.adapter, context.registry, budget)
        ):
            raise ValidationError("invalid Rust warm start")
        partition_ids = {p: i for i, p in enumerate(problem.partitions)}
        payload = {
            "schema_version": 1,
            "partitions": len(partition_ids),
            "candidates": [
                {
                    "id": p.id,
                    "partition": partition_ids[p.partition],
                    "scores": score,
                    "usage": [row[i] for row in c.rows],
                }
                for i, (p, score) in enumerate(zip(paths, scores))
            ],
            "bounds": c.bounds,
            "conflicts": sorted(c.conflicts),
            "warm_start": [positions[p.id] for p in warm_start],
            "time_limit_ms": max(0, int((budget.remaining - 0.02) * 1000)),
            "node_limit": self.node_limit,
        }
        wire = json.dumps(payload, allow_nan=False)
        budget.check()
        process = subprocess.Popen(
            [str(executable)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            pending = wire
            while True:
                budget.check()
                try:
                    stdout, stderr = process.communicate(input=pending, timeout=min(0.02, budget.remaining))
                    break
                except subprocess.TimeoutExpired:
                    pending = None
        except BaseException:
            process.kill()
            process.communicate()
            raise
        if process.returncode:
            raise ConfigurationError("Rust backend rejected request: " + stderr[:500])
        result = json.loads(stdout)
        if result.get("schema_version") != 1:
            raise ValidationError("invalid native protocol version")
        for key in ("nodes", "elapsed_ms", "resource_bound_prunes", "bounded_resource_rows"):
            value = result.get(key)
            if value is not None:
                if type(value) is not int or value < 0:
                    raise ValidationError("invalid native selection diagnostics")
                self._diagnostics[key] = value
        indices = result["selected"]
        if any(type(i) is not int or not 0 <= i < len(paths) for i in indices) or len(set(indices)) != len(
            indices
        ):
            raise ValidationError("invalid native selection indices")
        selected = tuple(paths[i] for i in indices)
        if selected:
            errors = validate_selection(problem, selected, context.adapter, context.registry, budget)
            actual = evaluate(problem, selected, context.registry).phase_values
            if (
                errors
                or len(actual) != len(result["scores"])
                or any(
                    not math.isclose(a, v / scale, rel_tol=1e-10, abs_tol=1e-9)
                    for a, v, scale in zip(actual, result["scores"], scales)
                )
            ):
                raise ValidationError("native result disagrees with independent validation")
        complete = result["status"] == "OPTIMAL" and bool(selected)
        return SelectionResult(
            selected=selected,
            status=result["status"],
            proof_scope="bank" if complete else "none",
            phase_optimal=tuple(complete for _ in problem.objective.stages) if selected else (),
        )
