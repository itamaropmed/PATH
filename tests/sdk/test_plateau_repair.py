"""Independent bottleneck neighborhoods and the separate experimental handoff."""

import random
from types import SimpleNamespace

import pytest

from examples.sdk.hexaly_study.plateau_campaign import Plateau
from pathopt import ExecutionMode as M
from pathopt import ModeScheduleModel as S
from pathopt import ModeTask as T
from pathopt.budget import Budget
from pathopt.errors import CheckpointError, ConfigurationError
from pathopt.mode_schedule import ModeAdapter, ModeCPGenerator


def test_tight_machine_chain_includes_nonterminal_predecessor():
    data = S(
        tasks=(
            T(id="a", modes=(M(duration=2, demands={"r": 1}),)),
            T(id="b", modes=(M(duration=2, demands={"r": 1}),)),
            T(id="c", modes=(M(duration=1, demands={"q": 1}),)),
        ),
        capacities={"r": 1, "q": 1},
        blocks={"a": ("a",), "b": ("b",), "c": ("c",)},
    )
    adapter = ModeAdapter(data)
    warm = [(0, 0), (0, 2), (0, 0)]
    assert data.evaluate(warm) == 4
    g = ModeCPGenerator(adaptive=True, neighborhood="critical")
    assert g.critical_blocks(adapter, warm) == {"a", "b"}
    # Idle time breaks a tight chain; cumulative capacity does not create a fake unary arc.
    assert g.critical_blocks(adapter, [(0, 0), (0, 3), (0, 0)]) == {"b"}
    cumulative = data.model_copy(update={"capacities": {"r": 2, "q": 1}})
    assert g.critical_blocks(ModeAdapter(cumulative), warm) == {"b"}
    g.round = 1
    relaxed = g.relaxed_blocks(adapter, warm, random.Random(2))
    assert relaxed & {"a", "b"}
    restored = ModeCPGenerator(adaptive=True, neighborhood="critical")
    restored.restore_state(g.checkpoint_state())
    assert restored.diagnostics == g.diagnostics
    with pytest.raises(CheckpointError):
        ModeCPGenerator(adaptive=True).restore_state(g.checkpoint_state())


def test_critical_repair_matches_tiny_optimum_and_preserves_incumbent():
    data = S(
        tasks=tuple(
            T(id=k, modes=(M(duration=2, demands={"r": 1}), M(duration=2, demands={"q": 1})))
            for k in ("a", "b", "c")
        ),
        capacities={"r": 1, "q": 1},
        precedence=(("a", "c"),),
    )
    adapter = ModeAdapter(data)
    warm = [(0, 0), (0, 2), (0, 4)]
    g = ModeCPGenerator(adaptive=True, neighborhood="critical")
    g.round = 3  # Full release is still mandatory at the fourth round.
    ctx = SimpleNamespace(adapter=adapter, problem=None, incumbent=adapter.split(warm), rng=random.Random(0))
    proposals = list(g.generate(ctx, Budget.seconds(2)))
    # Chain a->c gives a lower bound of four, independently of the optimizer.
    assert proposals and min(data.evaluate(adapter.reconstruct(None, p.paths)) for p in proposals) == 4
    assert data.evaluate(warm) == 6


def test_plateau_requires_observed_feasible_incumbent_and_quiet_interval():
    policy = Plateau(100, minimum=3, stall=2)
    trace = SimpleNamespace(events=[])
    assert not policy(trace, 104)
    trace.events.append({"seconds": 1, "objective": 9})
    assert not policy(trace, 102.9)
    trace.events.append({"seconds": 2.5, "objective": 8})
    assert not policy(trace, 104)
    assert policy(trace, 104.5) and policy.triggered == 4.5
    with pytest.raises(ValueError):
        Plateau(0, 0, 2)


def test_gap_queue_respects_direction_missing_results_and_fallbacks():
    from examples.sdk.hexaly_study.gap_audit import audit

    def case(name, p, c, h, direction="minimize"):
        return {
            "instance": name,
            "direction": direction,
            "methods": {
                "PATH": {"median": p},
                "CP-SAT": {"median": c, "trials": [{"seed_only": True}]},
                "Hexaly": {"median": h},
            },
        }

    result = audit(
        {
            "rows": [
                case("loss", 29, 26, 29),
                case("gain", 12, 10, 11, "maximize"),
                case("missing", 5, None, 5),
                case("tie", 1, 1, 1),
            ]
        },
        "fixed",
    )
    rows = {r["instance"]: r for r in result["rows"]}
    assert rows["loss"]["state"] == "behind"
    assert rows["loss"]["relative_gaps"]["CP-SAT"] == pytest.approx(3 / 26)
    assert rows["gain"]["state"] == "strictly_ahead_of_tested_competitors"
    assert rows["missing"]["state"] == "incomplete_comparison"
    assert rows["tie"]["state"] == "tie_with_best_competitor"
    assert rows["gain"]["caveats"] == ["CP-SAT: seed-only fallback present"]


@pytest.mark.parametrize("arm,expected_warm", [("restart", 10), ("path", 7), ("cp", 7)])
def test_intervention_retains_incumbent_then_restarts_only_after_stop(
    arm, expected_warm, tmp_path, monkeypatch
):
    from contextlib import nullcontext

    from examples.sdk.hexaly_study import plateau_campaign as campaign

    data = S(tasks=(T(id="x", modes=(M(duration=1),)),), horizon_limit=30)
    monkeypatch.setitem(campaign.READERS, "synthetic", lambda path: data)
    monkeypatch.setattr(S, "construct", lambda self, budget: [(0, 9)])
    monkeypatch.setattr(campaign, "license_token", lambda budget: nullcontext())
    calls = []

    def fake_hex(wrapper, budget, common, trace, seed, stop_policy=None):
        calls.append(wrapper.evaluate(common))
        if stop_policy is not None:
            stop_policy.triggered = 3
        else:
            # A worse restart must never overwrite the validated incumbent.
            trace.record([(0, 19)], "bad_restart")
        return "FEASIBLE", "none"

    def repair(wrapper, initial, budget, trace, seed, method):
        assert wrapper.evaluate(initial) == 10 and method == arm
        trace.record([(0, 6)], "repair")

    monkeypatch.setattr(campaign, "_solve_hexaly", fake_hex)
    monkeypatch.setattr(campaign, "independent_repair", repair)
    path = tmp_path / "synthetic"
    path.write_text("synthetic")
    row = campaign.trial(
        {"template": "synthetic", "path": str(path)},
        {
            "seconds": 20,
            "workers": 1,
            "initial_seconds": 6,
            "repair_seconds": 7,
            "minimum_seconds": 3,
            "stall_seconds": 2,
        },
        0,
        arm,
    )
    assert not row["errors"] and calls == [10, expected_warm]
    assert row["objective_at_budget"] == expected_warm
    assert row["stages"][-1]["post_restart_improvement"] is False


@pytest.mark.parametrize("trigger,proof", [(None, "none"), (3, "global")])
def test_no_repair_without_stall_evidence_or_after_proof(trigger, proof, tmp_path, monkeypatch):
    from contextlib import nullcontext

    from examples.sdk.hexaly_study import plateau_campaign as campaign

    data = S(tasks=(T(id="x", modes=(M(duration=1),)),), horizon_limit=30)
    monkeypatch.setitem(campaign.READERS, "synthetic", lambda path: data)
    monkeypatch.setattr(campaign, "license_token", lambda budget: nullcontext())
    calls = []

    def fake_hex(wrapper, budget, common, trace, seed, stop_policy=None):
        calls.append("hexaly")
        stop_policy.triggered = trigger
        return "FEASIBLE", proof

    monkeypatch.setattr(campaign, "_solve_hexaly", fake_hex)
    path = tmp_path / "synthetic"
    path.write_text("synthetic")
    row = campaign.trial(
        {"template": "synthetic", "path": str(path)},
        {
            "seconds": 20,
            "workers": 1,
            "initial_seconds": 6,
            "repair_seconds": 7,
            "minimum_seconds": 3,
            "stall_seconds": 2,
        },
        0,
        "path",
    )
    assert not row["errors"] and calls == ["hexaly"] and len(row["stages"]) == 1


def test_order_repair_moves_fixed_tasks_but_retains_their_machine_sequence():
    data = S(
        tasks=tuple(T(id=k, modes=(M(duration=1, demands={"r": 1}),)) for k in ("a", "b", "c")),
        capacities={"r": 1},
        blocks={k: (k,) for k in ("a", "b", "c")},
        horizon_limit=10,
        precedence=(("a", "c"),),
    )
    adapter = ModeAdapter(data)
    warm = [(0, 0), (0, 4), (0, 2)]
    g = ModeCPGenerator(adaptive=True, neighborhood="critical", fix_starts=False, fix_order=True)
    g.relaxed_blocks = lambda *args: {"a"}
    ctx = SimpleNamespace(adapter=adapter, problem=None, incumbent=adapter.split(warm), rng=random.Random(0))
    proposals = list(g.generate(ctx, Budget.seconds(2)))
    assert proposals
    for p in proposals:
        points = adapter.reconstruct(None, p.paths)
        assert data.evaluate(points) == 3  # Resource load gives an independent lower bound.
        assert points[1][1] >= points[2][1] + 1  # c before b, even though both moved.
    with pytest.raises(CheckpointError):
        ModeCPGenerator(adaptive=True, neighborhood="critical", fix_starts=False).restore_state(
            g.checkpoint_state()
        )
    with pytest.raises(ConfigurationError):
        ModeCPGenerator(fix_order=True)


def test_order_repair_does_not_serialize_cumulative_capacity():
    data = S(
        tasks=(
            T(id="a", modes=(M(duration=1, demands={"q": 1}),)),
            T(id="b", modes=(M(duration=1, demands={"r": 1}),)),
            T(id="c", modes=(M(duration=1, demands={"r": 1}),)),
        ),
        capacities={"r": 2, "q": 1},
        horizon_limit=10,
    )
    adapter = ModeAdapter(data)
    warm = [(0, 0), (0, 1), (0, 0)]
    g = ModeCPGenerator(adaptive=True, fix_starts=False, fix_order=True)
    g.relaxed_blocks = lambda *args: {next(b for b, ids in adapter.blocks.items() if "a" in ids)}
    ctx = SimpleNamespace(adapter=adapter, problem=None, incumbent=adapter.split(warm), rng=random.Random(0))
    proposals = list(g.generate(ctx, Budget.seconds(2)))
    assert proposals and min(data.evaluate(adapter.reconstruct(None, p.paths)) for p in proposals) == 1
