import itertools
import random

import pytest
from ortools.sat.python import cp_model

from pathopt import ExecutionMode as M
from pathopt import ModeScheduleModel as S
from pathopt import ModeTask as T
from pathopt import SearchContext, default_registry
from pathopt.budget import Budget
from pathopt.mode_schedule import ModeSelector, mode_cp_model


def oracle(data):
    best = None
    domains = [
        [(k, t) for k, m in enumerate(task.modes) for t in range(task.release, data.horizon - m.duration + 1)]
        for task in data.tasks
    ]
    for point in itertools.product(*domains):
        try:
            value = data.evaluate(point)
            if best is None or value < best:
                best = value
        except ValueError:
            pass
    return best


def cases():
    return [
        S(
            tasks=(
                T(id="a", modes=(M(duration=2, demands={"r": 1}), M(duration=1, demands={"s": 1}))),
                T(id="b", modes=(M(duration=2, demands={"r": 1}),)),
            ),
            capacities={"r": 1, "s": 1},
        ),
        S(
            tasks=(
                T(
                    id="a",
                    modes=(
                        M(duration=1, demands={"r": 1}, consumption={"w": 3}),
                        M(duration=3, demands={"r": 1}, consumption={"w": 1}),
                    ),
                ),
                T(
                    id="b",
                    modes=(
                        M(duration=1, demands={"r": 1}, consumption={"w": 3}),
                        M(duration=3, demands={"r": 1}, consumption={"w": 1}),
                    ),
                ),
            ),
            capacities={"r": 1},
            budgets={"w": 4},
        ),
        S(
            tasks=(
                T(id="a", modes=(M(duration=2, demands={"r": 1}),)),
                T(id="b", modes=(M(duration=1, demands={"r": 1}),), release=1),
            ),
            capacities={"r": 2},
            precedence=(("a", "b"),),
        ),
        S(
            tasks=(T(id="a", modes=(M(duration=0, demands={"r": 10}),)), T(id="b", modes=(M(duration=0),))),
            capacities={"r": 0},
            precedence=(("a", "b"),),
        ),
        S(tasks=(T(id="a", modes=(M(duration=2),), release=1, latest_end=1),), capacities={}),
    ]


@pytest.mark.parametrize("data", cases())
def test_full_cp_matches_exhaustive_independent_validator(data):
    expected = oracle(data)
    model, starts, modes, _ = mode_cp_model(data, Budget.seconds(2))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    status = solver.solve(model)
    if expected is None:
        assert status == cp_model.INFEASIBLE
    else:
        assert status == cp_model.OPTIMAL
        point = [(solver.value(m), solver.value(t)) for m, t in zip(modes, starts)]
        assert data.evaluate(point) == expected == round(solver.objective_value)


def test_joint_paths_and_nonrenewable_global_selection():
    data = cases()[1].model_copy(update={"blocks": {"one": ("a",), "two": ("b",)}})
    registry = default_registry()
    problem, adapter = data.problem(registry)
    bank = {p.id: p for points in [[(0, 0), (1, 1)], [(1, 0), (0, 3)]] for p in adapter.split(points)}
    selector = ModeSelector()
    result = selector.solve(
        SearchContext(problem, adapter, registry, random.Random(2)), tuple(bank.values()), Budget.seconds(2)
    )
    assert result.selected and data.evaluate(adapter.reconstruct(problem, result.selected)) == 4
    assert result.proof_scope in ("none", "bank")
    assert selector.hypergraph.relations


def test_permutation_rule_cannot_be_silently_dropped():
    data = S(
        tasks=tuple(
            T(id=i, modes=(M(duration=1, demands={r: 1}),))
            for i, r in [("a0", "r"), ("a1", "s"), ("b0", "r"), ("b1", "s")]
        ),
        capacities={"r": 1, "s": 1},
        precedence=(("a0", "a1"), ("b0", "b1")),
        permutation_groups=(("a0", "b0"), ("a1", "b1")),
    )
    with pytest.raises(ValueError, match="permutation"):
        data.evaluate([(0, 0), (0, 3), (0, 1), (0, 2)])
    assert oracle(data) == 3
    model, starts, modes, _ = mode_cp_model(data, Budget.seconds(2))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    assert solver.solve(model) == cp_model.OPTIMAL
    assert data.evaluate([(solver.value(m), solver.value(t)) for m, t in zip(modes, starts)]) == 3


def test_internal_block_conflicts_and_mode_tampering_rejected():
    data = S(
        tasks=(
            T(id="a", modes=(M(duration=2, demands={"r": 1}),)),
            T(id="b", modes=(M(duration=2, demands={"r": 1}),)),
        ),
        capacities={"r": 1},
        blocks={"joint": ("a", "b")},
    )
    registry = default_registry()
    problem, adapter = data.problem(registry)
    assert adapter.validate_candidate(problem, adapter.split([(0, 0), (0, 0)])[0])
    good = adapter.split([(0, 0), (0, 2)])[0]
    assert not adapter.validate_candidate(problem, good)
    bad = good.model_copy(update={"payload": {**good.payload, "end": 0}})
    assert adapter.validate_candidate(problem, bad)
    with pytest.raises(ValueError):
        S(tasks=data.tasks, capacities=data.capacities, blocks={"x": ("a",), "y": ("a", "b")})


def test_mode_sdk_end_to_end_and_joint_block_graph():
    data = cases()[0].model_copy(update={"blocks": {"job": ("a", "b")}})
    result = data.solve(1, workers=1, capture_hypergraph=True)
    assert result.selected and not result.errors, result.errors
    assert data.evaluate(result.solution) == 2
    assert result.hypergraph["nodes"] and result.hypergraph["symbolic_relations"]


def test_initial_schedule_is_owned_and_admitted_without_generation():
    from pathopt import ExecutionMode, ModeScheduleModel, ModeTask

    data = ModeScheduleModel(tasks=(ModeTask(id="a", modes=(ExecutionMode(duration=2),)),))
    data = data.model_copy(update={"horizon_limit": 4})
    initial = [[0, 1]]

    def change_caller_input(*_):
        initial[0][1] = 999

    result = data.solve(
        seconds=0.2,
        workers=1,
        initial=initial,
        generators=(),
        on_incumbent=change_caller_input,
        capture_hypergraph=True,
    )
    assert result.solution == [(0, 1)] or result.solution == [[0, 1]]
    assert data.evaluate(result.solution) == 3
    assert not result.errors
    assert result.proof_scope in ("none", "bank")
    assert initial[0][1] == 999


def test_custom_mode_plugins_can_reuse_a_registry_across_problems():
    from pathopt import ExecutionMode, ModeScheduleModel, ModeTask, PluginSpec, SolutionProposal
    from pathopt.mode_schedule import ModeSelector
    from pathopt.registry import default_registry

    class ClientGenerator:
        cooperative = True
        stateless = True

        def generate(self, ctx, budget):
            points = ctx.adapter.data.construct(budget)
            if points is not None:
                yield SolutionProposal(paths=ctx.adapter.split(points))

    registry = default_registry()
    registry.register("generator", "client_search", ClientGenerator)
    registry.register("selector", "client_master", ModeSelector)
    before = registry.names("generator")
    for duration in (2, 3):
        data = ModeScheduleModel(tasks=(ModeTask(id="a", modes=(ExecutionMode(duration=duration),)),))
        result = data.solve(
            seconds=0.2,
            workers=1,
            registry=registry,
            generators=(PluginSpec(name="client_search"),),
            selector=PluginSpec(name="client_master"),
        )
        assert data.evaluate(result.solution) == duration
        assert not result.errors
    assert registry.names("generator") == before
    assert "mode_schedule" not in registry.names("adapter")


def test_initial_feasibility_and_cancellation_are_enforced():
    import threading

    from pathopt import ExecutionMode, ModeScheduleModel, ModeTask

    data = ModeScheduleModel(tasks=(ModeTask(id="a", modes=(ExecutionMode(duration=2),)),))
    with pytest.raises(ValueError):
        data.solve(initial=[[0, -1]])
    cancel = threading.Event()
    cancel.set()
    result = data.solve(seconds=1, workers=1, cancel=cancel)
    assert result.status == "CANCELLED"
    assert not result.selected


def test_fast_common_order_validation_matches_pairwise_semantics_with_zero_ties():
    import random
    from pathopt import ExecutionMode, ModeTask, ModeScheduleModel

    rng = random.Random(307)
    for _ in range(80):
        jobs, stages = rng.randrange(1, 7), rng.randrange(1, 5)
        durations = [[rng.randrange(0, 6) for _ in range(jobs)] for _ in range(stages)]
        names = tuple(tuple(f"m{m}j{j}" for j in range(jobs)) for m in range(stages))
        model = ModeScheduleModel(
            tasks=tuple(
                ModeTask(id=names[m][j], modes=(ExecutionMode(duration=durations[m][j]),))
                for m in range(stages)
                for j in range(jobs)
            ),
            permutation_groups=names,
            horizon_limit=100,
        )
        points = [(0, rng.randrange(0, 25)) for _ in model.tasks]
        if rng.random() < 0.5:
            order = rng.sample(range(jobs), jobs)
            for m in range(stages):
                end = 0
                for j in order:
                    points[m * jobs + j] = (0, end)
                    end += durations[m][j]
        ends = [start + task.modes[0].duration for task, (_, start) in zip(model.tasks, points)]
        expected = all(
            all(ends[m * jobs + j] <= points[m * jobs + k][1] for m in range(stages))
            or all(ends[m * jobs + k] <= points[m * jobs + j][1] for m in range(stages))
            for j in range(jobs)
            for k in range(j + 1, jobs)
        )
        if expected:
            assert model.evaluate(points) == max(ends)
        else:
            with pytest.raises(ValueError, match="permutation"):
                model.evaluate(points)
