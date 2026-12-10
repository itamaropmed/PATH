"""Original BPPC/CBPP semantics cross-checked against both backend encodings."""

import pytest
from ortools.sat.python import cp_model

from pathopt import PackingInstance
from pathopt.budget import Budget
from pathopt.packing import packing_cp_model, packing_assignment_model
from pathopt.packing_templates import parse_packing_instance, read_packing_instance, PACKING_VARIANTS
from pathopt.errors import UnsupportedFeature


def partitions(n):
    def visit(labels):
        if len(labels) == n:
            yield [[i for i, k in enumerate(labels) if k == b] for b in range(max(labels) + 1)]
        else:
            for b in range(max(labels, default=-1) + 2):
                yield from visit([*labels, b])

    yield from visit([])


def optimum(original):
    values = []
    for bins in partitions(len(original.weights)):
        try:
            values.append(original.evaluate(bins))
        except ValueError:
            pass
    return min(values)


@pytest.mark.parametrize(
    "original",
    [
        PackingInstance(family="bppc", capacity=10, weights=(1, 1, 1), conflicts=((0, 1), (1, 2), (0, 2))),
        PackingInstance(family="bppc", capacity=10, weights=(6, 4, 5, 5), conflicts=((1, 0), (0, 1))),
        PackingInstance(family="cbpp", capacity=10, weights=(1, 1, 1), colors=(0, 0, 1), color_count=2),
        PackingInstance(family="cbpp", capacity=10, weights=(6, 4, 5, 5), colors=(0, 1, 1, 0), color_count=3),
        PackingInstance(family="cbpp", capacity=1, weights=(0, 0, 0), colors=(0, 0, 1), color_count=2),
    ],
)
def test_original_rules_backend_encodings_and_path_match_exhaustive_optimum(original):
    expected = optimum(original)
    data = original.to_model()
    assert original.lower_bound() <= expected
    for bins in partitions(len(original.weights)):
        try:
            a = original.evaluate(bins)
        except ValueError:
            with pytest.raises(ValueError):
                data.evaluate(bins)
        else:
            assert a == data.evaluate(bins)
    warm = data.first_fit()
    for assignment in [False, True]:
        builder = packing_assignment_model if assignment else packing_cp_model
        model, choices, used = builder(data, len(warm), Budget.seconds(2), warm)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        assert solver.solve(model) == cp_model.OPTIMAL
        bins = [[] for _ in warm]
        for i, v in enumerate(choices):
            selected = next(b for b, x in enumerate(v) if solver.value(x)) if assignment else solver.value(v)
            bins[selected].append(i)
        assert original.evaluate(bins) == solver.value(used) == expected
    result = original.solve(0.3, workers=1, seed=0)
    assert not result.errors and original.evaluate(p.payload["items"] for p in result.selected) == expected


def test_public_identifiers_are_reconciled_and_conflicts_are_undirected(tmp_path):
    text = "3 10\n3 2 1\n1 4\n2 3 3\n"
    p = tmp_path / "renamed.data"
    p.write_text(text)
    original = read_packing_instance(p, "bppc")
    assert original.weights == (4, 3, 2)
    assert original.conflicts == ((0, 2), (1, 2))
    with pytest.raises(ValueError, match="conflicting"):
        original.evaluate([[0, 2], [1]])


@pytest.mark.parametrize(
    "family,text",
    [
        ("bppc", "2 10\n1 2\n1 3\n"),
        ("bppc", "1 10\n1 2 1\n"),
        ("bppc", "1 10\n1 2 0\n"),
        ("bppc", "1 10\n1 2 2\n"),
        ("bppc", "1 10\n1 -1\n"),
        ("bppc", "1 10\n1 11\n"),
        ("bppc", "1 10 0\n1 2\n"),
        ("bppc", "1 10\n1 2\ntrailing\n"),
        ("cbpp", "1 2 10\n3 2\n"),
        ("cbpp", "1 2 10\n3 -1\n"),
        ("cbpp", "1 0 10\n3 0\n"),
        ("cbpp", "1 2 10\n3 0 0\n"),
        ("cbpp", "2 2 10\n3 0\n"),
        ("unknown", "1 10\n1 2\n"),
    ],
)
def test_invalid_public_records_are_rejected(family, text):
    with pytest.raises(ValueError):
        parse_packing_instance(text, family)


def test_color_encoding_ignores_unused_labels_and_original_validator_detects_tampering():
    original = PackingInstance(
        family="cbpp", capacity=10, weights=(1, 1, 1), colors=(100, 900, 100), color_count=1000
    )
    assert original.to_model().capacities == (10, 1)
    for bins in ([[0, 2], [1]], [[0, 1]], [[0, 1], [1, 2]], [[False, 1], [2]]):
        with pytest.raises(ValueError):
            original.evaluate(bins)
    # A bad backend vector cannot fool the independent original-rule validator.
    assert original.to_model().model_copy(update={"sizes": ((1, 0),) * 3}).evaluate([[0, 1, 2]]) == 1
    with pytest.raises(ValueError, match="same color"):
        original.evaluate([[0, 1, 2]])


def test_variants_are_real_catalogue_runners_and_large_color_encodings_fail_clearly(tmp_path):
    from examples.sdk.hexaly_study.catalogue_campaign import RUNNERS, plan

    assert len(RUNNERS) == 25
    for name, family in PACKING_VARIANTS.items():
        folder = tmp_path / name
        folder.mkdir()
        (folder / "tiny.txt").write_text(
            "3 10\n1 1 2\n2 1\n3 1\n" if family == "bppc" else "3 2 10\n1 0\n1 1\n1 0\n"
        )
    rows = {r["id"]: r for r in plan(tmp_path)["templates"]}
    assert all(rows[name]["status"] == "ready_to_attempt" for name in PACKING_VARIANTS)
    original = PackingInstance(
        family="cbpp",
        capacity=10,
        weights=(1,) * 3000,
        colors=tuple(i for i in range(1500) for _ in range(2)),
        color_count=1500,
    )
    with pytest.raises(UnsupportedFeature, match="resource cells"):
        original.to_model()


@pytest.mark.parametrize("seed", range(20))
def test_two_color_exact_matching_agrees_with_exhaustive_original_partitions(seed):
    import random

    rng = random.Random(seed)
    original = PackingInstance(
        family="cbpp",
        capacity=10,
        weights=tuple(rng.randrange(11) for _ in range(6)),
        colors=tuple(rng.randrange(2) for _ in range(6)),
        color_count=2,
    )
    bins = original.two_color_packing()
    assert original.evaluate(bins) == optimum(original)
    result = original.solve(2, workers=1)
    assert not result.errors and result.proof_scope == "global"
    assert result.objective.raw["bins"] == optimum(original)
    assert result.diagnostics["original_certificate"]["backend"] == "exact_two_color_threshold_matching"


def test_general_color_solver_and_global_bound_stop_are_distinct():
    from pathopt import PackingModel

    original = PackingInstance(family="cbpp", capacity=10, weights=(4, 3, 3), colors=(0, 1, 2), color_count=3)
    with pytest.raises(UnsupportedFeature, match="at most two"):
        original.two_color_packing()
    result = original.solve(1, workers=1)
    assert not result.errors and result.objective.raw["bins"] == 1
    assert result.proof_scope == "global"
    with pytest.raises(ValueError):
        original.solve(1, pair_matching=1)
    # Proved seed is retained and returned before native worker startup.
    result = PackingModel(sizes=((6,), (4,)), capacities=(10,)).solve(0.1, workers=1)
    assert result.selected and not result.errors and result.proof_scope == "global"
    assert result.stop_reason == "global_bound"


def test_exact_matching_respects_scheduler_and_callback_failure_drops_proof():
    original = PackingInstance(
        family="cbpp", capacity=10, weights=(6, 4, 5, 5), colors=(0, 1, 1, 0), color_count=2
    )
    result = original.solve(2, workers=4, continuous=True)
    assert not result.errors and result.proof_scope == "global"
    assert result.diagnostics["scheduler"]["mode"] == "asynchronous"

    def fail(*args):
        raise RuntimeError("callback failed")

    result = original.solve(2, workers=1, on_incumbent=fail)
    assert result.selected and result.errors and result.proof_scope == "none"
    assert original.evaluate(p.payload["items"] for p in result.selected) == 2


def test_general_packing_path_preserves_the_matching_ablation():
    original = PackingInstance(
        family="cbpp", capacity=10, weights=(6, 4, 5, 5), colors=(0, 1, 2, 0), color_count=3
    )
    result = original.solve(1, workers=1, pair_matching=False)
    assert not result.errors and original.evaluate(p.payload["items"] for p in result.selected) == 2
    assert "original_certificate" not in result.diagnostics


def test_unique_color_constraints_are_redundant_and_do_not_expand_quadratically():
    original = PackingInstance(
        family="cbpp", capacity=10, weights=(1,) * 1500, colors=tuple(range(1500)), color_count=1500
    )
    assert original.to_model().capacities == (10,)
    assert len(original.to_model().sizes) == 1500
