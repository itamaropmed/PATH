"""Explicit candidate hypergraphs and exact weighted selection.

A linear hyperedge constrains a weighted sum of selected nodes. Conflicts,
coverage, capacity and forbidden joint selections have distinct semantics.
Symbolic relations retain their original backend encoding; they are never
silently replaced by pairwise conflicts. CP-SAT is the initial MWIS backend.
"""

from __future__ import annotations

import copy
import math
from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction

from ortools.sat.python import cp_model

from .errors import ConfigurationError, UnsupportedFeature, ValidationError
from .models import fingerprint


@dataclass(frozen=True)
class Hyperedge:
    id: str
    coefficients: tuple[tuple[str, int], ...]
    minimum: int = 0
    maximum: int | None = None
    kind: str = "capacity"

    def __post_init__(self):
        ids = [key for key, _ in self.coefficients]
        if (
            len(ids) != len(set(ids))
            or any(type(n) is not int or n < 0 for _, n in self.coefficients)
            or type(self.minimum) is not int
            or self.minimum < 0
            or self.maximum is not None
            and (type(self.maximum) is not int or self.maximum < self.minimum)
        ):
            raise ConfigurationError("invalid weighted hyperedge")

    def satisfied(self, selected):
        total = sum(value for node, value in self.coefficients if node in selected)
        return total >= self.minimum and (self.maximum is None or total <= self.maximum)


@dataclass(frozen=True)
class SymbolicRelation:
    id: str
    kind: str
    nodes: tuple[str, ...]
    parameters: dict = field(default_factory=dict)


@dataclass(frozen=True)
class GraphDelta:
    revision: int
    added: tuple[str, ...]
    removed: tuple[str, ...]


class CandidateHypergraph:
    """Owned candidate nodes, explicit bounded hyperedges and original global relations.

    Node updates are transactional and retain stable IDs. Membership rows are
    rebuilt for changed banks by domain builders; the backend model is rebuilt
    per solve. This is not an incremental CP-SAT solver API.
    """

    def __init__(self):
        self.nodes = {}
        self.edges = ()
        self.relations = ()
        self.weights = {}
        self.constant = Fraction(0)
        self.additive = False
        self.revision = 0
        self.added_total = self.removed_total = 0
        self.delta = GraphDelta(0, (), ())
        self._signature = None
        self.solved_revision = None

    def update(self, paths, edges=(), relations=(), *, weights=None, constant=0, additive=False):
        paths = tuple(paths)
        nodes = {p.id: p.model_copy(deep=True) for p in paths}
        if len(nodes) != len(paths):
            raise ValidationError("hypergraph node IDs must be unique")
        for key in nodes.keys() & self.nodes.keys():
            if nodes[key].model_dump(exclude={"source", "revision"}) != self.nodes[key].model_dump(
                exclude={"source", "revision"}
            ):
                raise ValidationError("an existing hypergraph node changed its decisions or metrics")
        edges, relations = tuple(edges), tuple(relations)
        if len({e.id for e in edges}) != len(edges) or len({r.id for r in relations}) != len(relations):
            raise ValidationError("hypergraph relation IDs must be unique")
        if any(key not in nodes for e in edges for key, _ in e.coefficients):
            raise ValidationError("hyperedge references a missing candidate")
        if any(key not in nodes for r in relations for key in r.nodes):
            raise ValidationError("symbolic relation references a missing candidate")
        owned_weights = {
            key: Fraction(str(value)) if isinstance(value, float) else Fraction(value)
            for key, value in (weights or {}).items()
        }
        if set(owned_weights) - nodes.keys() or additive and set(owned_weights) != nodes.keys():
            raise ValidationError("additive graph weights must cover exactly its nodes")
        signature = fingerprint(
            {
                "nodes": sorted(nodes),
                "edges": [e.__dict__ for e in edges],
                "relations": [r.__dict__ for r in relations],
                "weights": {k: str(v) for k, v in owned_weights.items()},
                "constant": str(Fraction(constant)),
                "additive": additive,
            }
        )
        added, removed = (
            tuple(sorted(nodes.keys() - self.nodes.keys())),
            tuple(sorted(self.nodes.keys() - nodes.keys())),
        )
        if signature != self._signature:
            self.revision += 1
            self.added_total += len(added)
            self.removed_total += len(removed)
        self.nodes, self.edges, self.relations = nodes, edges, copy.deepcopy(relations)
        self.weights, self.constant, self.additive = owned_weights, Fraction(constant), additive
        self.delta = GraphDelta(self.revision, added, removed)
        self._signature = signature
        return self.delta

    def validate(self, selected, *, evaluate_symbolic=None):
        ids = set(selected)
        if not ids <= self.nodes.keys() or any(not e.satisfied(ids) for e in self.edges):
            return False
        if self.relations:
            if evaluate_symbolic is None:
                raise UnsupportedFeature("symbolic relations require their original evaluator")
            return bool(evaluate_symbolic(tuple(self.nodes[key] for key in ids)))
        return True

    def encode_edges(self, model, choices, budget=None):
        for edge in self.edges:
            if budget:
                budget.check()
            expression = sum(coefficient * choices[key] for key, coefficient in edge.coefficients)
            if edge.minimum:
                model.add(expression >= edge.minimum)
            if edge.maximum is not None:
                model.add(expression <= edge.maximum)

    def stats(self):
        return {
            "revision": self.revision,
            "solved_revision": self.solved_revision,
            "nodes": len(self.nodes),
            "hyperedges": len(self.edges),
            "symbolic_relations": len(self.relations),
            "memberships": sum(len(e.coefficients) for e in self.edges),
            "added_total": self.added_total,
            "removed_total": self.removed_total,
            "additive_objective": self.additive,
            "mode": "weighted_independent_set_with_bounds"
            if self.additive and not self.relations
            else "generalized_weighted_selection",
        }

    def snapshot(self):
        return {
            "schema_version": "1.0",
            **self.stats(),
            "nodes": [
                {
                    "id": key,
                    "partition": p.partition,
                    "path": p.model_dump(mode="json"),
                    "weight": str(self.weights[key]) if key in self.weights else None,
                }
                for key, p in sorted(self.nodes.items())
            ],
            "hyperedges": [copy.deepcopy(e.__dict__) for e in self.edges],
            "symbolic_relations": [copy.deepcopy(r.__dict__) for r in self.relations],
            "objective_constant": str(self.constant),
        }

    def solve_mwis(self, budget, *, seed=0, warm_start=(), max_coefficient_scale=1_000_000):
        """Exact weighted selection for an additive graph with no opaque relations."""
        if not self.additive or self.relations:
            raise UnsupportedFeature("standalone MWIS requires additive weights and fully encoded hyperedges")
        from .selectors import solve_cp

        budget.check()
        model = cp_model.CpModel()
        choices = {key: model.new_bool_var("node_" + str(i)) for i, key in enumerate(self.nodes)}
        self.encode_edges(model, choices, budget)
        warm = set(warm_start)
        for key, variable in choices.items():
            model.add_hint(variable, int(key in warm))
        scale = math.lcm(*(value.denominator for value in self.weights.values())) if self.weights else 1
        if scale > max_coefficient_scale:
            raise ConfigurationError("MWIS weight precision exceeds the integer scale")
        expression = sum(int(value * scale) * choices[key] for key, value in self.weights.items())
        model.maximize(expression)
        error = model.validate()
        if error:
            raise ConfigurationError(error)
        solver, status = solve_cp(model, budget, seed)
        self.solved_revision = self.revision
        selected = (
            tuple(key for key, choice in choices.items() if solver.value(choice))
            if status in (cp_model.FEASIBLE, cp_model.OPTIMAL)
            else ()
        )
        if selected and not self.validate(selected):
            raise ValidationError("MWIS selection violates its hypergraph")
        return {
            "selected": selected,
            "status": solver.status_name(status),
            "objective": float(self.constant + sum(self.weights[key] for key in selected))
            if status in (cp_model.FEASIBLE, cp_model.OPTIMAL)
            else None,
            "proof_scope": "bank" if status == cp_model.OPTIMAL else "none",
            "bound": solver.best_objective_bound / scale + float(self.constant)
            if status in (cp_model.FEASIBLE, cp_model.OPTIMAL)
            else None,
        }


def partition_edges(problem, paths):
    groups = defaultdict(list)
    for path in paths:
        groups[path.partition].append((path.id, 1))
    return [
        Hyperedge("partition:" + key, tuple(groups[key]), 1, 1, "exactly_one") for key in problem.partitions
    ]


def expression_dependencies(node):
    if node["op"] == "variable":
        return {node["index"]}
    if node["op"] == "selected_min":
        return set(node["indices"])
    if node["op"] == "constant":
        return set()
    if node["op"] == "indicator":
        return expression_dependencies(node["left"]) | expression_dependencies(node["right"])
    if node["op"] == "element":
        return expression_dependencies(node["index"])
    if "args" in node:
        return set().union(*(expression_dependencies(n) for n in node["args"]))
    return expression_dependencies(node["arg"])


def model_hypergraph(graph, problem, paths, *, budget=None, max_pair_checks=100_000):
    """Compile explicit candidate relations; preserve all n-ary/global model rules."""
    from .modeling import check_schedule, evaluate_node

    data = problem.data
    blocks = {b["name"]: b["indices"] for b in data["blocks"]}
    owner = {index: name for name, indices in blocks.items() for index in indices}
    base = [v["lower"] for v in data["variables"]]
    by_partition = defaultdict(list)
    points = {}
    for path in paths:
        point = list(base)
        for index, value in zip(blocks[path.partition], path.payload["values"]):
            point[index] = value
        points[path.id] = point
        by_partition[path.partition].append(path)
    edges = partition_edges(problem, paths)
    relations = []
    pair_checks = 0
    for index, rule in enumerate(data["rules"]):
        if budget:
            budget.check()
        nodes = (
            rule.get("args", [])
            if rule["kind"] in {"all_different", "global_cardinality"}
            else (
                [rule["left"], rule["right"]]
                if rule["kind"] == "relation"
                else [t["start"] for t in rule["tasks"]]
            )
        )
        dependencies = set().union(*(expression_dependencies(n) for n in nodes))
        groups = sorted({owner[i] for i in dependencies})
        participants = tuple(p.id for name in groups for p in by_partition[name])
        rule_id = "rule:" + str(index)
        single = {**data, "rules": [rule]}
        if len(groups) <= 1:
            for key in participants:
                if not check_schedule(single, points[key]):
                    edges.append(Hyperedge(rule_id + ":" + key, ((key, 1),), 0, 0, "forbidden_node"))
            if not groups and not check_schedule(single, base):
                edges.append(Hyperedge(rule_id, (), 1, 1, "infeasible_constant"))
        elif (
            len(groups) == 2
            and rule["kind"] != "cumulative"
            and pair_checks + len(by_partition[groups[0]]) * len(by_partition[groups[1]]) <= max_pair_checks
        ):
            for left in by_partition[groups[0]]:
                for right in by_partition[groups[1]]:
                    if budget:
                        budget.check()
                    point = list(points[left.id])
                    for i, value in zip(blocks[right.partition], right.payload["values"]):
                        point[i] = value
                    pair_checks += 1
                    if not check_schedule(single, point):
                        edges.append(
                            Hyperedge(
                                rule_id + ":" + left.id + ":" + right.id,
                                ((left.id, 1), (right.id, 1)),
                                0,
                                1,
                                "pair_conflict",
                            )
                        )
        else:
            # This is a typed n-ary relation with explicit node incidence. Its
            # original CP encoding stays in the master, including capacities >1.
            relations.append(SymbolicRelation(rule_id, rule["kind"], participants, copy.deepcopy(rule)))

    def separable(node):
        op = node["op"]
        if op in {"constant", "variable"}:
            return True
        if op == "add":
            return all(separable(n) for n in node["args"])
        if op == "multiply":
            return separable(node["arg"])
        return len({owner[i] for i in expression_dependencies(node)}) <= 1

    additive = separable(data["objective"])
    baseline = data["sense"] * evaluate_node(data["objective"], base)
    weights = (
        {
            key: data["sense"] * evaluate_node(data["objective"], point) - baseline
            for key, point in points.items()
        }
        if additive
        else {}
    )
    if not additive:
        relations.append(
            SymbolicRelation(
                "objective", "global_objective", tuple(p.id for p in paths), copy.deepcopy(data["objective"])
            )
        )
    graph.update(
        paths, edges, relations, weights=weights, constant=baseline if additive else 0, additive=additive
    )
    return graph


def problem_hypergraph(graph, problem, paths, registry, *, budget=None):
    """Build declared generic rows using indexed memberships, with exact fallbacks."""
    from .constraints import Capacity, Coverage, Incompatible, Precedence

    edges = partition_edges(problem, paths)
    relations = []
    tasks = defaultdict(list)
    usage = defaultdict(list)
    for path in paths:
        node_id = path.id
        for task in path.tasks:
            tasks[task].append((node_id, 1))
        for key, value in path.usage.items():
            if value:
                usage[key].append((node_id, value))
    for spec in problem.constraints:
        if budget:
            budget.check()
        plugin = registry.get("constraint", spec.plugin)
        p = spec.parameters
        if spec.scope == "path" and spec.kind == "hard":
            for path in paths:
                if plugin.violation(problem, (path,), spec):
                    edges.append(Hyperedge(spec.id + ":" + path.id, ((path.id, 1),), 0, 0, "forbidden_node"))
            continue
        if spec.kind == "soft" or spec.scope == "path":
            relations.append(
                SymbolicRelation(
                    spec.id, "plugin_constraint", tuple(x.id for x in paths), spec.model_dump(mode="json")
                )
            )
            continue
        if type(plugin) is Capacity and not p.get("activations"):
            edges.append(Hyperedge(spec.id, tuple(usage[p["key"]]), 0, p["capacity"], "capacity"))
        elif type(plugin) is Coverage:
            edges.append(
                Hyperedge(
                    spec.id, tuple(tasks[p["task"]]), p.get("minimum", 1), p.get("maximum", 1), "coverage"
                )
            )
        elif type(plugin) is Incompatible:
            counts = defaultdict(int)
            for task in set(p["tasks"]):
                for key, _ in tasks[task]:
                    counts[key] += 1
            edges.append(Hyperedge(spec.id, tuple(sorted(counts.items())), 0, 1, "conflict_group"))
        elif type(plugin) is Precedence:
            before = {key for key, _ in tasks[p["before"]]}
            after = {key for key, _ in tasks[p["after"]]}
            by_id = {path.id: path for path in paths}
            for a in before:
                for b in after:
                    if budget:
                        budget.check()
                    if by_id[a].payload["end"] > by_id[b].payload["start"]:
                        coefficients = ((a, 1),) if a == b else ((a, 1), (b, 1))
                        edges.append(
                            Hyperedge(
                                spec.id + ":" + a + ":" + b,
                                coefficients,
                                0,
                                0 if a == b else 1,
                                "precedence_conflict",
                            )
                        )
        elif callable(getattr(plugin, "hypergraph_edges", None)):
            edges.extend(plugin.hypergraph_edges(problem, paths, spec))
        else:
            relations.append(
                SymbolicRelation(
                    spec.id, "plugin_constraint", tuple(x.id for x in paths), spec.model_dump(mode="json")
                )
            )
    additive = (
        len(problem.objective.stages) == 1
        and all(k.scope == "path" for k in problem.objective.kpis if k.role != "report")
        and not any(s.kind == "soft" for s in problem.constraints)
    )
    weights = {}
    if additive:
        stage = problem.objective.stages[0]
        weights = {
            path.id: sum(
                (1 if k.role == "gain" else -1)
                * Fraction(str(stage.weights.get(k.id, 0)))
                * Fraction(str(path.metrics[k.id]))
                / Fraction(str(k.scale))
                for k in problem.objective.kpis
                if k.role != "report"
            )
            for path in paths
        }
    else:
        relations.append(
            SymbolicRelation(
                "objective",
                "global_or_lexicographic_objective",
                tuple(p.id for p in paths),
                problem.objective.model_dump(mode="json"),
            )
        )
    graph.update(
        paths, edges, relations, weights=weights, constant=problem.objective.constant, additive=additive
    )
    return graph


def project_hypergraph(graph, problem, paths, project, *, budget=None, max_pair_checks=100_000):
    """Explicit fixed-path precedence conflicts plus temporal resource hyperedges."""
    edges = partition_edges(problem, paths)
    relations = []
    groups = defaultdict(list)
    checks = 0
    for path in paths:
        groups[path.partition].append(path)
    for index, (before, after) in enumerate(project.precedence):
        if budget:
            budget.check()
        left, right = groups[before], groups[after]
        if checks + len(left) * len(right) > max_pair_checks:
            relations.append(
                SymbolicRelation(
                    "precedence:" + str(index),
                    "precedence",
                    tuple(p.id for p in [*left, *right]),
                    {"before": before, "after": after},
                )
            )
            continue
        for a in left:
            for b in right:
                if budget:
                    budget.check()
                checks += 1
                if a.payload["end"] > b.payload["start"]:
                    edges.append(
                        Hyperedge(
                            "precedence:" + str(index) + ":" + a.id + ":" + b.id,
                            ((a.id, 1), (b.id, 1)),
                            0,
                            1,
                            "precedence_conflict",
                        )
                    )
    activities = {a.id: a for a in project.activities}
    for resource, capacity in project.capacities.items():
        intervals = []
        for path in paths:
            task = activities[path.partition]
            demand = task.demands.get(resource, 0)
            if task.duration and demand:
                intervals.append(
                    {
                        "node": path.id,
                        "start": path.payload["start"],
                        "end": path.payload["end"],
                        "demand": demand,
                    }
                )
        if intervals:
            relations.append(
                SymbolicRelation(
                    "resource:" + resource,
                    "temporal_capacity",
                    tuple(row["node"] for row in intervals),
                    {"capacity": capacity, "intervals": intervals},
                )
            )
    relations.append(
        SymbolicRelation(
            "objective", "maximum_end_time", tuple(p.id for p in paths), {"field": "end", "sense": "minimize"}
        )
    )
    graph.update(paths, edges, relations, additive=False)
    return graph
