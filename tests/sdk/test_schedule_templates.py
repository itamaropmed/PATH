import itertools
import os
import time
from dataclasses import dataclass

import pytest
from ortools.sat.python import cp_model

from pathopt import ExecutionMode as M
from pathopt import ModeScheduleModel as S
from pathopt import ModeTask as T
from pathopt.budget import Budget
from pathopt.mode_schedule import mode_cp_model
from pathopt.schedule_templates import (
    flexible_jobs,
    flow_shop,
    open_shop,
    parallel_cp_model,
    parallel_machines,
    parallel_structure,
    read_fjsp,
    read_flow_shop,
    read_open_shop,
    read_parallel,
    read_psplib_mm,
)


def model_cases():
    return [
        (
            "job-shop-scheduling-problem-jssp",
            flexible_jobs([[[(0, 2)], [(1, 1)]], [[(1, 1)], [(0, 2)]]], 2),
            4,
        ),
        (
            "resource-constrained-project-scheduling-problem-rcpsp",
            S(
                tasks=(
                    T(id="a", modes=(M(duration=2, demands={"r": 1}),)),
                    T(id="b", modes=(M(duration=1, demands={"r": 1}),)),
                ),
                capacities={"r": 1},
                precedence=(("a", "b"),),
            ),
            3,
        ),
        ("flexible-job-shop-problem-fjsp", flexible_jobs([[[(0, 2), (1, 1)], [(0, 1)]], [[(0, 2)]]], 2), 3),
        ("parallel-machine-scheduling-problem-pms", parallel_machines([2, 3, 1], 2), 3),
        ("flow-shop-problem", flow_shop([[2, 1], [1, 2]]), 4),
        ("open-shop-scheduling-problem-ossp", open_shop([[[(0, 2)], [(1, 1)]], [[(0, 1)], [(1, 2)]]], 2), 3),
        (
            "multi-mode-resource-constrained-project-scheduling-mrcpsp",
            S(
                tasks=(
                    T(id="a", modes=(M(duration=2, demands={"r": 2}),)),
                    T(id="b", modes=(M(duration=1, demands={"r": 1}),)),
                ),
                capacities={"r": 2},
            ),
            3,
        ),
        (
            "multi-mode-resource-constrained-project-scheduling-mrcpsp",
            S(
                tasks=(
                    T(id="zero", modes=(M(duration=0, demands={"r": 9}),)),
                    T(id="b", modes=(M(duration=1, demands={"r": 1}),)),
                ),
                capacities={"r": 1},
            ),
            1,
        ),
        (
            "multi-mode-resource-constrained-project-scheduling-mrcpsp",
            S(
                tasks=(
                    T(
                        id="a",
                        modes=(
                            M(duration=1, demands={"r": 1}, consumption={"w": 3}),
                            M(duration=3, demands={"r": 1}, consumption={"w": 1}),
                        ),
                    ),
                ),
                capacities={"r": 1},
                budgets={"w": 2},
            ),
            3,
        ),
    ]


@pytest.mark.parametrize("template,data,expected", model_cases())
def test_specialized_template_models_match_tiny_oracles(template, data, expected):
    domains = [
        [(k, t) for k, m in enumerate(task.modes) for t in range(data.horizon - m.duration + 1)]
        for task in data.tasks
    ]
    values = []
    for point in itertools.product(*domains):
        try:
            values.append(data.evaluate(point))
        except ValueError:
            pass
    assert min(values) == expected
    model, starts, modes, _ = mode_cp_model(data, Budget.seconds(2))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    assert solver.solve(model) == cp_model.OPTIMAL
    assert data.evaluate([(solver.value(k), solver.value(t)) for k, t in zip(modes, starts)]) == expected
    seed = data.construct(Budget.seconds(1))
    if seed is not None:
        assert data.evaluate(seed) >= expected


def test_parallel_fast_model_requires_exact_structure():
    data = parallel_machines([2, 3, 1], 2)
    model, _, decode = parallel_cp_model(data, Budget.seconds(1))
    solver = cp_model.CpSolver()
    assert solver.solve(model) == cp_model.OPTIMAL and data.evaluate(decode(solver)) == 3
    changed = data.model_copy(update={"precedence": ((data.tasks[0].id, data.tasks[1].id),)})
    assert parallel_structure(changed) is None
    with pytest.raises(ValueError):
        parallel_cp_model(changed, Budget.seconds(1))


def test_strict_fjsp_parallel_and_flow_readers(tmp_path):
    p = tmp_path / "data.txt"
    p.write_text("2 2 1.5\n2 2 1 2 2 1 1 1 1\n1 1 1 2\n")
    data = read_fjsp(p)
    assert len(data.tasks) == 3 and len(data.tasks[0].modes) == 2
    p.write_text(p.read_text() + "99\n")
    with pytest.raises(ValueError):
        read_fjsp(p)
    p.write_text("p p_cmax 3 2\n2 3 1 0\n")
    assert len(read_parallel(p).tasks) == 3
    p.write_text("p p_cmax 3 2\n2 3 1 9\n")
    with pytest.raises(ValueError):
        read_parallel(p)
    p.write_text("2 2 0 0 0\n2 1\n1 2\n")
    assert read_flow_shop(p).permutation_groups


def test_open_shop_job_exclusivity_and_reference_trailer(tmp_path):
    p = tmp_path / "open.txt"
    p.write_text("nb_jobs nb_machines\n2 2 0 0 0 0\nTimes\n2 1\n1 2\nMachines\n1 2\n1 2\n3\n")
    data = read_open_shop(p)
    with pytest.raises(ValueError):
        data.evaluate([(0, 0), (0, 0), (0, 2), (0, 1)])
    assert data.evaluate([(0, 0), (0, 2), (0, 2), (0, 0)]) == 3


def test_mm_reader_preserves_nonrenewable_modes(tmp_path):
    p = tmp_path / "tiny.mm"
    p.write_text("""projects : 1
jobs (incl. supersource/sink ): 3
horizon : 10
RESOURCES
 - renewable : 1 R
 - nonrenewable : 1 N
 - doubly constrained : 0 D
PROJECT INFORMATION:
pronr. #jobs rel.date duedate tardcost MPM-Time
1 1 0 0 0 0
PRECEDENCE RELATIONS:
jobnr. #modes #successors successors
1 1 1 2
2 2 1 3
3 1 0
REQUESTS/DURATIONS:
jobnr. mode duration R 1 N 1
1 1 0 0 0
2 1 1 1 3
  2 3 1 1
3 1 0 0 0
RESOURCEAVAILABILITIES:
R 1 N 1
1 2
""")
    data = read_psplib_mm(p)
    assert data.budgets == {"N0": 2} and len(data.tasks[1].modes) == 2
    with pytest.raises(ValueError, match="budget"):
        data.evaluate([(0, 0), (0, 0), (0, 1)])
    assert data.evaluate([(0, 0), (1, 0), (0, 3)]) == 3


@dataclass
class Wrapper:
    model: S
    template_id: str
    family: str = "mode_schedule"

    def evaluate(self, point):
        return self.model.evaluate(point)


@pytest.mark.skipif(not os.environ.get("PATHOPT_TEST_HEXALY"), reason="explicit licensed test opt-in")
@pytest.mark.parametrize("template,data,expected", model_cases())
def test_licensed_mode_models_match_independent_oracles(template, data, expected):
    pytest.importorskip("hexaly.optimizer")
    from examples.sdk.hexaly_study.hexaly_backend import solve_hexaly
    from examples.sdk.hexaly_study.models import Trace

    common = data.construct(Budget.seconds(1))
    trace = Trace(Wrapper(data, template), time.monotonic())
    status, _ = solve_hexaly(trace.data, Budget.seconds(2), common, trace, 0)
    assert status in ("OPTIMAL", "FEASIBLE")
    assert trace.best == expected


def test_jobshop_reader_preserves_operation_order_and_explicit_loader(tmp_path):
    from pathopt import load_schedule
    from pathopt.errors import ConfigurationError

    path = tmp_path / "shop.txt"
    path.write_text("nb_jobs nb_machines\n2 2 0 0 0 0\nTimes\n2 1\n1 2\nMachines\n1 2\n2 1\n")
    data = load_schedule("job-shop-scheduling-problem-jssp", path)
    assert data.evaluate([(0, 0), (0, 2), (0, 0), (0, 2)]) == 4
    with pytest.raises(ValueError, match="precedence"):
        data.evaluate([(0, 1), (0, 0), (0, 1), (0, 0)])
    with pytest.raises(ConfigurationError, match="unsupported"):
        load_schedule("unknown-format", path)


def test_patterson_reader_checks_coverage_and_trailing_input(tmp_path):
    from pathopt import load_schedule

    path = tmp_path / "tiny.rcp"
    text = "3 1\n1\n0 0 1 2\n2 1 1 3\n0 0 0\n"
    path.write_text(text)
    data = load_schedule("resource-constrained-project-scheduling-problem-rcpsp", path)
    assert data.evaluate([(0, 0), (0, 0), (0, 2)]) == 2
    path.write_text(text + "9\n")
    with pytest.raises(ValueError, match="trailing"):
        load_schedule("resource-constrained-project-scheduling-problem-rcpsp", path)
    path.write_text(text.replace("1 3", "1 4"))
    with pytest.raises(ValueError, match="successor"):
        load_schedule("resource-constrained-project-scheduling-problem-rcpsp", path)
