import itertools
import json
import os
import subprocess
from pathlib import Path

import pytest
from ortools.sat.python import cp_model

from examples.sdk.hexaly_study.data import Aircraft
from examples.sdk.hexaly_study.models import Trace, solve_model
from examples.sdk.hexaly_study.scheduling import (
    JobShop,
    greedy_jobshop,
    jobshop_model,
    polish_aircraft,
    strengthened_aircraft,
)
from pathopt import (
    ConstraintSpec,
    KPISpec,
    ObjectiveSpec,
    Optimizer,
    PathBank,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SolutionProposal,
    SolveConfig,
    default_registry,
)
from pathopt.budget import Budget


def proposal_problem():
    paths = [
        PathCandidate(partition="a", tasks=("x",), metrics={"g": 8}, payload={"v": 0}),
        PathCandidate(partition="b", metrics={"g": 1}, payload={"v": 0}),
        PathCandidate(partition="a", metrics={"g": 10}, payload={"v": 1}),
        PathCandidate(partition="b", tasks=("x",), metrics={"g": 0}, payload={"v": 1}),
    ]
    p = ProblemSpec(
        id="coordinated",
        family="test",
        partitions=("a", "b"),
        objective=ObjectiveSpec(kpis=(KPISpec(id="g"),)),
        constraints=(ConstraintSpec(id="exact", plugin="coverage", parameters={"task": "x"}),),
        data={"candidates": [x.model_dump() for x in paths]},
    )
    return p, paths


def test_proposal_replaces_protection_atomically():
    _, paths = proposal_problem()
    bank = PathBank(("a", "b"), 2, 1)
    assert bank.admit_solution(paths[:2], lambda p: True, lambda p: p.metrics["g"])
    before = bank.report()
    ids = {p.id for p in bank.candidates}
    assert not bank.admit_solution(paths[2:], lambda p: p.partition == "a", lambda p: p.metrics["g"])
    assert bank.report() == before and {p.id for p in bank.candidates} == ids
    assert bank.admit_solution(paths[2:], lambda p: True, lambda p: p.metrics["g"])
    assert {p.id for p in bank.candidates} == {p.id for p in paths[2:]}


def test_engine_accepts_valid_coordinated_improvement_and_emits_owned_event():
    p, paths = proposal_problem()
    reg = default_registry()

    class Generator:
        cooperative = True

        def __init__(self):
            self.round = 0
            self.exhausted = False

        def generate(self, ctx, budget):
            self.round += 1
            if self.round <= 2:
                yield SolutionProposal(paths=tuple(paths[(self.round - 1) * 2 : self.round * 2]))
            self.exhausted = self.round >= 2

    reg.register("generator", "complete", Generator)
    events = []

    def observe(elapsed, selected, report):
        events.append(report.value)
        selected[0].metrics["g"] = -999
        report.raw["g"] = -999

    result = Optimizer(reg).solve(
        p,
        SolveConfig(
            time_limit_s=1,
            alpha=2,
            per_partition_limit=1,
            generators=(PluginSpec(name="complete"),),
            selector=PluginSpec(name="enumerate"),
        ),
        on_incumbent=observe,
    )
    assert result.objective.value == 10 and events == [9, 10] and not result.errors


def test_engine_discards_infeasible_complete_proposal():
    p, paths = proposal_problem()
    reg = default_registry()

    class Bad:
        cooperative = True
        exhausted = True

        def generate(self, ctx, budget):
            yield SolutionProposal(paths=(paths[0], paths[3]))

    reg.register("generator", "bad", Bad)
    r = Optimizer(reg).solve(p, SolveConfig(time_limit_s=0.05, alpha=2, generators=(PluginSpec(name="bad"),)))
    assert not r.selected and r.bank_counts["rejected"] >= 2


def test_jobshop_full_cp_matches_enumeration():
    d = JobShop([[[0, 3], [1, 2]], [[1, 2], [0, 1]]], 2)
    candidates = [
        list(itertools.permutations(i for i, r in enumerate(d.resource) if r == m)) for m in range(2)
    ]
    values = []
    for orders in itertools.product(*candidates):
        try:
            values.append(d.evaluate(orders))
        except ValueError:
            pass
    model, decode, _ = jobshop_model(d, Budget.seconds(1), greedy_jobshop(d))
    _solver, status, solution = solve_model(model, decode, Budget.seconds(1), 0)
    assert status == cp_model.OPTIMAL and d.evaluate(solution) == min(values) == 5
    with pytest.raises(ValueError):
        d.evaluate([[0, 0], [1, 2]])


def test_aircraft_cuts_and_fixed_order_polish_match_oracles():
    d = Aircraft(3, [0] * 3, [3, 2, 4], [8] * 3, [1, 2, 1], [2, 1, 2], [[0, 2, 3], [1, 0, 2], [2, 2, 0]], 1)
    values = []
    for times in itertools.product(range(9), repeat=3):
        try:
            values.append(d.evaluate(list(times)))
        except ValueError:
            pass
    model, decode, _ = strengthened_aircraft(d, Budget.seconds(1), None)
    _, status, solution = solve_model(model, decode, Budget.seconds(1), 0)
    assert status == cp_model.OPTIMAL and d.evaluate(solution) == min(values)
    polished = polish_aircraft(d, [0, 1, 2], Budget.seconds(1))
    assert polished is not None
    restricted = []
    for times in itertools.product(range(9), repeat=3):
        if not times[0] < times[1] < times[2]:
            continue
        try:
            restricted.append(d.evaluate(list(times)))
        except ValueError:
            pass
    assert d.evaluate(polished) == min(restricted)


def test_native_jobshop_proposals_are_independently_feasible():
    binary = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-jobshop"
    if not binary.exists():
        pytest.skip("build native jobshop binary")
    d = JobShop([[[0, 3], [1, 2]], [[1, 2], [0, 1]]], 2)
    seed = greedy_jobshop(d)
    request = {
        "durations": d.durations,
        "precedence": d.precedence,
        "orders": seed,
        "seed": 5,
        "time_limit_ms": 20,
    }
    r = subprocess.run([str(binary)], input=json.dumps(request), text=True, capture_output=True, check=True)
    entries = json.loads(r.stdout)["improvements"]
    assert entries
    for entry in entries:
        assert d.evaluate(entry["orders"]) == entry["objective"]
    assert entries[-1]["objective"] <= d.evaluate(seed)


@pytest.mark.skipif(not os.environ.get("PATHOPT_TEST_HEXALY"), reason="explicit licensed test opt-in")
def test_hexaly_interval_jobshop_matches_tiny_optimum():
    import time

    from examples.sdk.hexaly_study.hexaly_backend import solve_hexaly

    d = JobShop([[[0, 3], [1, 2]], [[1, 2], [0, 1]]], 2)
    trace = Trace(d, time.monotonic())
    solve_hexaly(d, Budget.seconds(1), greedy_jobshop(d), trace, 0)
    assert trace.best == 5


@pytest.mark.parametrize("family", ["aircraft", "jobshop", "batch"])
def test_adaptive_repairs_preserve_feasibility_and_never_worsen(family):
    import random
    from types import SimpleNamespace

    from examples.sdk.hexaly_study.data import Batch
    from examples.sdk.hexaly_study.models import greedy
    from examples.sdk.hexaly_study.path_models import Adapter
    from examples.sdk.hexaly_study.scheduling import (
        AdaptiveAircraftLNSGenerator,
        AdaptiveJobLNSGenerator,
        BatchLNSGenerator,
        JobAdapter,
    )

    if family == "jobshop":
        d = JobShop([[[0, 3], [1, 2]], [[1, 2], [0, 1]]], 2)
        adapter = JobAdapter(d, greedy_jobshop(d))
        generator = AdaptiveJobLNSGenerator()
    elif family == "aircraft":
        d = Aircraft(
            3, [0] * 3, [3, 2, 4], [8] * 3, [1, 2, 1], [2, 1, 2], [[0, 2, 3], [1, 0, 2], [2, 2, 0]], 1
        )
        adapter = Adapter(d, greedy(d))
        generator = AdaptiveAircraftLNSGenerator()
    else:
        d = Batch(4, 2, [2, 2], [0, 0, 0, 0], [0, 0, 1, 1], [2, 2, 3, 3], [[2], [3], [], []])
        adapter = Adapter(d, greedy(d))
        generator = BatchLNSGenerator()
    ctx = SimpleNamespace(adapter=adapter, problem=None, incumbent=(), rng=random.Random(7))
    previous = d.evaluate(adapter.seed)
    # Exercise both the unrestricted first solve and the restricted repair branch.
    for _ in range(2):
        proposals = list(generator.generate(ctx, Budget.seconds(2, 1)))
        assert proposals
        solution = adapter.reconstruct(None, proposals[-1].paths)
        assert d.evaluate(solution) <= previous
        previous = d.evaluate(solution)
        ctx.incumbent = proposals[-1].paths
