import itertools
import json
import subprocess
from pathlib import Path

import pytest

from pathopt import MaxCutModel, read_maxcut
from pathopt.errors import ValidationError


@pytest.fixture
def cut_binary():
    p = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-maxcut"
    if not p.is_file():
        pytest.skip("build native maxcut executable")
    return str(p)


def test_reader_rejects_truncation_bad_indices_and_preserves_signed_parallel_edges(tmp_path):
    p = tmp_path / "graph"
    p.write_text("3 3\n1 2 -3\n1 2 4\n2 3 2\n")
    g = read_maxcut(p)
    assert g.evaluate([0, 1, 0]) == 3
    for text in ["3 1\n1 2", "3 1\n0 2 3", "3 1\n1 1 3"]:
        p.write_text(text)
        with pytest.raises(ValueError):
            read_maxcut(p)
    with pytest.raises(ValidationError):
        g.evaluate([0, True, 0])


def test_native_signed_graphs_are_valid_and_bounded_by_tiny_exhaustive_optima(cut_binary):
    import random

    rng = random.Random(9)
    for case in range(5):
        g = MaxCutModel(
            vertices=5, edges=tuple((i, j, rng.randrange(-4, 8)) for i in range(5) for j in range(i))
        )
        exact = max(g.evaluate(s) for s in itertools.product((0, 1), repeat=5))
        raw = subprocess.run(
            [cut_binary],
            input=json.dumps(
                {
                    "schema_version": 1,
                    "vertices": 5,
                    "edges": g.edges,
                    "sides": [0] * 5,
                    "workers": 2,
                    "seed": case,
                    "time_limit_ms": 30,
                }
            ),
            text=True,
            capture_output=True,
            check=True,
        )
        result = json.loads(raw.stdout)
        assert 0 <= result["objective"] == g.evaluate(result["sides"]) <= exact
        assert result["proof_scope"] == "none"


def test_cut_native_proposals_reach_validated_sdk_result(cut_binary):
    g = MaxCutModel(vertices=3, edges=((0, 1, 3), (1, 2, 4), (0, 2, -2)))
    r = g.solve(seconds=1, workers=2, executable=cut_binary)
    assert not r.errors and r.selected
    sides = [p.payload["side"] for p in sorted(r.selected, key=lambda p: int(p.partition))]
    assert g.evaluate(sides) == r.objective.raw["cut"] == 7
    assert r.proof_scope in ("none", "bank")


def test_warmup_is_opt_in_checkpointed_and_keeps_native_validation(cut_binary):
    from pathopt.maxcut import NativeCutGenerator
    from pathopt.errors import ConfigurationError

    graph = MaxCutModel(vertices=2, edges=((0, 1, 4),))
    generator = NativeCutGenerator(graph, (0, 0), cut_binary, 0.02)
    restored = NativeCutGenerator(graph, (0, 0), cut_binary, 0.02)
    restored.restore_state(generator.checkpoint_state())
    with pytest.raises(ConfigurationError):
        NativeCutGenerator(graph, (0, 0), cut_binary).restore_state(generator.checkpoint_state())
    for value in [True, 0, float("nan")]:
        with pytest.raises(ConfigurationError):
            NativeCutGenerator(graph, (0, 0), cut_binary, value)
    result = graph.solve(seconds=1, workers=2, executable=cut_binary, warmup_seconds=0.02)
    assert not result.errors and result.objective.raw["cut"] == 4


def test_graph_setup_is_charged_to_the_solve_deadline(monkeypatch, cut_binary):
    import pathopt.maxcut as module
    from pathopt.errors import BudgetExpired, ConfigurationError

    graph = MaxCutModel(vertices=2, edges=((0, 1, 1),))
    clock = iter([0.0, 2.0])
    monkeypatch.setattr(module, "monotonic", lambda: next(clock))
    with pytest.raises(BudgetExpired, match="setup exhausted"):
        graph.solve(seconds=1, executable=cut_binary)
    monkeypatch.setattr(module, "monotonic", lambda: 0.0)
    for value in [True, 0, float("inf")]:
        with pytest.raises(ConfigurationError):
            graph.solve(seconds=value, executable=cut_binary)
