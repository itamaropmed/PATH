import json
import os
from pathlib import Path
import random
import subprocess
import threading

import pytest

from pathopt import ConstraintSpec, KPISpec, ObjectivePhase, ObjectiveSpec, PathCandidate, ProblemSpec
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired, ConfigurationError, UnsupportedFeature
from pathopt.evaluation import evaluate
from pathopt.native import RustSelector
from pathopt.selectors import EnumeratingSelector


@pytest.fixture
def binary():
    path = Path(
        os.environ.get(
            "PATHOPT_RUST_BIN",
            Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-core",
        )
    )
    if not path.is_file():
        pytest.skip("build native/pathopt-core to run Rust integration tests")
    return str(path)


def test_rust_matches_exhaustive_seeded_banks(binary, context):
    rng = random.Random(20261129)
    for case in range(50):
        paths = [
            PathCandidate(
                partition=str(g),
                tasks=(str(rng.randrange(3)),),
                usage={"r": rng.randrange(4)},
                metrics={"gain": rng.randrange(-5, 15), "cost": rng.randrange(8)},
                payload={"id": i},
            )
            for g in range(4)
            for i in range(3)
        ]
        objective = ObjectiveSpec(
            kpis=(KPISpec(id="gain"), KPISpec(id="cost", role="penalty")),
            phases=(ObjectivePhase(id="priority", weights={"gain": 1}),),
            weights={"cost": 0.25},
            constant=19,
        )
        p = ProblemSpec(
            id=str(case),
            family="native-oracle",
            partitions=tuple(str(i) for i in range(4)),
            objective=objective,
            constraints=(
                ConstraintSpec(
                    id="capacity", plugin="capacity", parameters={"key": "r", "capacity": rng.randrange(2, 9)}
                ),
                ConstraintSpec(
                    id="coverage", plugin="coverage", parameters={"task": "0", "minimum": 1, "maximum": 2}
                ),
            ),
            data={"candidates": [v.model_dump() for v in paths]},
        )
        ctx = context(p)
        exact = EnumeratingSelector().solve(ctx, paths, Budget.seconds(2))
        native = RustSelector(executable=binary).solve(ctx, paths, Budget.seconds(2))
        assert bool(native.selected) == bool(exact.selected)
        if native.selected:
            assert (
                evaluate(p, native.selected, ctx.registry).phase_values
                == evaluate(p, exact.selected, ctx.registry).phase_values
            )
            assert native.proof_scope == "bank" and native.phase_optimal == (True, True)
        else:
            assert native.status == "INFEASIBLE_RESTRICTED_BANK"


def test_rust_node_limit_preserves_warm_start(binary, knapsack, context):
    ctx = context(knapsack)
    paths = tuple(ctx.adapter.catalog(knapsack))
    first = RustSelector(executable=binary).solve(ctx, paths, Budget.seconds(2))
    second = RustSelector(executable=binary, node_limit=1).solve(
        ctx, paths, Budget.seconds(2), first.selected
    )
    assert second.selected == first.selected and second.proof_scope == "none"


def test_rust_cancelled_budget(binary, knapsack, context):
    ctx = context(knapsack)
    signal = threading.Event()
    signal.set()
    with pytest.raises(BudgetExpired):
        RustSelector(executable=binary).solve(
            ctx, tuple(ctx.adapter.catalog(knapsack)), Budget.seconds(5, cancelled=signal)
        )


def test_rust_rejects_precision_loss(binary, knapsack, context):
    ctx = context(knapsack)
    paths = list(ctx.adapter.catalog(knapsack))
    paths[0] = paths[0].model_copy(update={"metrics": {"value": 0.123456789}})
    with pytest.raises(ConfigurationError, match="precision"):
        RustSelector(executable=binary).solve(ctx, paths, Budget.seconds(2))


def test_rust_rejects_unsupported_global_terms(knapsack, context):
    p = knapsack.model_copy(
        update={
            "constraints": (
                ConstraintSpec(id="active", plugin="active_limit", parameters={"keys": ["r"], "maximum": 1}),
            )
        }
    )
    ctx = context(p)
    with pytest.raises(UnsupportedFeature, match="no Rust encoding"):
        RustSelector().validate_capabilities(p, ctx.registry)


def test_native_protocol_rejects_malformed_input(binary):
    r = subprocess.run(
        [binary], input=json.dumps({"schema_version": 999, "unknown": True}), text=True, capture_output=True
    )
    assert r.returncode == 2 and "error" in json.loads(r.stderr)


def test_rust_accepts_independently_registered_encoding(binary, knapsack, context):
    from pathopt.constraints import Capacity

    class ClientCapacity(Capacity):
        def encode_rust(self, compilation, spec):
            compilation.add_row(
                [p.usage.get(spec.parameters["key"], 0) for p in compilation.paths],
                maximum=spec.parameters["capacity"],
            )

    problem = knapsack.model_copy(
        update={
            "constraints": tuple(
                s.model_copy(update={"plugin": "client_capacity"}) for s in knapsack.constraints
            )
        }
    )
    ctx = context(problem)
    ctx.registry.register("constraint", "client_capacity", ClientCapacity())
    paths = tuple(ctx.adapter.catalog(problem))
    result = RustSelector(executable=binary).solve(ctx, paths, Budget.seconds(2))
    assert evaluate(problem, result.selected, ctx.registry).value == 9


def test_rust_kills_unresponsive_child_on_cancellation(tmp_path, knapsack, context):
    import time

    executable = tmp_path / "stalled-backend"
    executable.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n")
    executable.chmod(0o700)
    ctx = context(knapsack)
    signal = threading.Event()
    timer = threading.Timer(0.06, signal.set)
    timer.start()
    started = time.monotonic()
    try:
        with pytest.raises(BudgetExpired):
            RustSelector(executable=str(executable)).solve(
                ctx, tuple(ctx.adapter.catalog(knapsack)), Budget.seconds(5, cancelled=signal)
            )
    finally:
        timer.cancel()
    assert time.monotonic() - started < 1


def test_native_selector_registered_end_to_end(binary, monkeypatch, knapsack):
    from pathopt import Optimizer, PluginSpec, SolveConfig, Status

    monkeypatch.setenv("PATHOPT_RUST_BIN", binary)
    result = Optimizer().solve(
        knapsack,
        SolveConfig(
            time_limit_s=0.8,
            alpha=6,
            selector=PluginSpec(name="rust"),
        ),
    )
    assert result.status == Status.FEASIBLE, result.errors
    assert result.objective.raw["value"] == 9
    assert result.proof_scope == "bank"


@pytest.mark.parametrize(
    "name,data",
    [
        (
            "knapsack",
            {
                "items": [{"id": "a", "weight": 2, "value": 3}, {"id": "b", "weight": 3, "value": 5}],
                "capacity": 3,
            },
        ),
        (
            "assignment",
            {
                "jobs": [{"id": "a", "costs": {"x": 1, "y": 4}}, {"id": "b", "costs": {"x": 2, "y": 1}}],
                "agents": [{"id": "x"}, {"id": "y"}],
            },
        ),
        (
            "scheduling",
            {
                "horizon": 2,
                "resources": [{"id": "r"}],
                "tasks": [{"id": "a", "duration": 1}, {"id": "b", "duration": 1}],
            },
        ),
        (
            "bin_packing",
            {
                "items": [{"id": "a", "size": 2}, {"id": "b", "size": 2}, {"id": "c", "size": 1}],
                "bins": 2,
                "capacity": 3,
            },
        ),
        (
            "set_cover",
            {
                "elements": ["a", "b"],
                "sets": [
                    {"id": "x", "elements": ["a"], "cost": 1},
                    {"id": "y", "elements": ["a", "b"], "cost": 2},
                ],
            },
        ),
        (
            "cvrp",
            {
                "customers": [
                    {"id": "a", "position": [1, 0], "demand": 1},
                    {"id": "b", "position": [2, 0], "demand": 1},
                    {"id": "c", "position": [3, 0], "demand": 1},
                ],
                "vehicles": 2,
                "capacity": 2,
            },
        ),
        (
            "vrptw",
            {
                "customers": [
                    {"id": "a", "position": [1, 0], "window": [0, 3], "service": 1},
                    {"id": "b", "position": [2, 0], "window": [0, 6]},
                    {"id": "c", "position": [3, 0], "window": [0, 8]},
                ],
                "vehicles": 2,
                "capacity": 2,
                "horizon": 10,
            },
        ),
    ],
)
def test_native_resource_bounds_across_template_domains(name, data, binary, context):
    from pathopt.templates import build

    p = build(name, data)
    ctx = context(p)
    bank = tuple(ctx.adapter.catalog(p))
    exact = EnumeratingSelector().solve(ctx, bank, Budget.seconds(2))
    selector = RustSelector(executable=binary)
    native = selector.solve(ctx, bank, Budget.seconds(2))
    assert native.selected and native.proof_scope == "bank"
    assert (
        evaluate(p, native.selected, ctx.registry).phase_values
        == evaluate(p, exact.selected, ctx.registry).phase_values
    )
    assert selector.diagnostics["bounded_resource_rows"] >= 0


def test_native_selection_statistics_reach_result(binary, knapsack, registry):
    from pathopt import Optimizer, PluginSpec, SolveConfig

    result = Optimizer(registry).solve(
        knapsack,
        SolveConfig(
            time_limit_s=1, alpha=6, selector=PluginSpec(name="rust", parameters={"executable": binary})
        ),
    )
    assert not result.errors and result.objective.raw["value"] == 9
    assert result.diagnostics["selector"]["backend"]["nodes"] >= 0
    assert result.diagnostics["selector"]["backend"]["resource_bound_prunes"] >= 0
