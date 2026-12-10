import itertools
import random
from fractions import Fraction

import pytest

from pathopt import CandidateHypergraph, Hyperedge, Model, PathCandidate, SymbolicRelation, default_registry
from pathopt.budget import Budget
from pathopt.errors import UnsupportedFeature, ValidationError
from pathopt.hypergraph import model_hypergraph


def node(name, weight=0):
    return PathCandidate(partition=name, payload={"name": name}, metrics={"w": weight})


def test_explicit_weighted_mwis_matches_exhaustive_subsets():
    rng = random.Random(44)
    for _ in range(15):
        nodes = [node(str(i), rng.randint(-2, 10)) for i in range(6)]
        rows = [
            Hyperedge(
                str(k), tuple((p.id, rng.randint(1, 3)) for p in rng.sample(nodes, 3)), 0, rng.randint(2, 5)
            )
            for k in range(4)
        ]
        graph = CandidateHypergraph()
        graph.update(nodes, rows, weights={p.id: Fraction(p.metrics["w"]) for p in nodes}, additive=True)
        expected = max(
            sum(p.metrics["w"] for p, b in zip(nodes, bits) if b)
            for bits in itertools.product([0, 1], repeat=6)
            if graph.validate([p.id for p, b in zip(nodes, bits) if b])
        )
        result = graph.solve_mwis(Budget.seconds(1))
        assert result["objective"] == expected and result["proof_scope"] == "bank"


def test_three_way_capacity_does_not_turn_into_pairwise_exclusion():
    nodes = [node(str(i), i + 1) for i in range(3)]
    graph = CandidateHypergraph()
    graph.update(
        nodes,
        [Hyperedge("shared", tuple((p.id, 1) for p in nodes), 0, 2)],
        weights={p.id: i + 1 for i, p in enumerate(nodes)},
        additive=True,
    )
    assert graph.validate([nodes[0].id, nodes[1].id])
    assert not graph.validate([p.id for p in nodes])
    assert graph.solve_mwis(Budget.seconds(1))["objective"] == 5


def test_graph_delta_eviction_snapshot_ownership_and_atomic_failure():
    a, b, c = node("a"), node("b"), node("c")
    graph = CandidateHypergraph()
    graph.update([a, b], [Hyperedge("row", ((a.id, 1), (b.id, 1)), 0, 1)])
    revision = graph.revision
    delta = graph.update([a, c], [Hyperedge("row", ((a.id, 1), (c.id, 1)), 0, 1)])
    assert delta.added == (c.id,) and delta.removed == (b.id,) and graph.revision == revision + 1
    snapshot = graph.snapshot()
    snapshot["nodes"][0]["path"]["payload"]["name"] = "edited"
    assert all(p.payload["name"] != "edited" for p in graph.nodes.values())
    before = graph.snapshot()
    with pytest.raises(ValidationError):
        graph.update([a, c], [Hyperedge("dangling", ((b.id, 1),), 0, 1)])
    assert graph.snapshot() == before


def test_symbolic_global_terms_are_never_ignored_by_standalone_mwis():
    a = node("a")
    graph = CandidateHypergraph()
    graph.update(
        [a], relations=[SymbolicRelation("global", "custom", (a.id,))], weights={a.id: 1}, additive=True
    )
    with pytest.raises(UnsupportedFeature):
        graph.solve_mwis(Budget.seconds(1))
    with pytest.raises(UnsupportedFeature):
        graph.validate([a.id])


def test_algebraic_solver_exports_real_nodes_and_conflict_edges():
    model = Model()
    x = model.int_var(0, 3, name="x")
    y = model.int_var(0, 3, name="y")
    model.constraint(x + y <= 3)
    model.maximize(x + 2 * y)
    result = model.solve(seconds=0.5, capture_hypergraph=True)
    assert result.objective == 6 and not result.errors
    graph = result.hypergraph
    assert graph["nodes"] and graph["hyperedges"] and graph["additive_objective"]
    assert result.raw.diagnostics["selector"]["hypergraph"]["nodes"] == len(graph["nodes"])


def test_global_maximum_remains_a_generalized_hypergraph_objective():
    model = Model()
    x = model.int_var(0, 3, name="x")
    y = model.int_var(0, 3, name="y")
    model.constraint(x + y >= 3)
    model.minimize(model.max([x, y]))
    result = model.solve(seconds=0.5, capture_hypergraph=True)
    assert result.objective == 2 and not result.errors
    assert not result.hypergraph["additive_objective"]
    assert any(r["kind"] == "global_objective" for r in result.hypergraph["symbolic_relations"])


def test_joint_path_blocks_keep_internal_correlations_in_graph_selection():
    model = Model()
    x = model.int_var(0, 1, name="x")
    y = model.int_var(0, 1, name="y")
    model.path_block("joint", [x, y])
    model.maximize(x + y)
    registry = default_registry()
    problem, adapter = model.problem(registry)
    paths = [adapter.split([0, 1])[0], adapter.split([1, 0])[0]]
    graph = model_hypergraph(CandidateHypergraph(), problem, paths)
    result = graph.solve_mwis(Budget.seconds(1))
    assert result["objective"] == 1 and len(result["selected"]) == 1
