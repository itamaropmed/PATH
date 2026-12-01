import os
import time
import pytest
from examples.sdk.hexaly_study.mode_backend import disjunctive_options
from examples.sdk.hexaly_study.mode_campaign import Data
from examples.sdk.hexaly_study.models import Trace
from pathopt import ExecutionMode as M, ModeScheduleModel as S, ModeTask as T
from pathopt.budget import Budget
from pathopt.schedule_templates import flexible_jobs


def test_structured_detection_preserves_mode_to_machine_mapping():
    data = flexible_jobs([[[(1, 2), (0, 3)]], [[(0, 2)]]], 2)
    resources, options = disjunctive_options(data)
    assert resources == ["m0", "m1"]
    assert options == [{1: 0, 0: 1}, {0: 0}]


@pytest.mark.parametrize(
    "data",
    [
        S(tasks=(T(id="a", modes=(M(duration=1, demands={"r": 2}),)),), capacities={"r": 2}),
        S(
            tasks=(T(id="a", modes=(M(duration=1, demands={"r": 1}), M(duration=2, demands={"r": 1}))),),
            capacities={"r": 1},
        ),
        S(tasks=(T(id="a", modes=(M(duration=0, demands={"r": 1}),)),), capacities={"r": 1}),
    ],
)
def test_structured_detection_refuses_unsupported_semantics(data):
    with pytest.raises(ValueError):
        disjunctive_options(data)


@pytest.mark.skipif(not os.environ.get("PATHOPT_TEST_HEXALY"), reason="explicit licensed test opt-in")
def test_licensed_structured_model_matches_tiny_independent_optimum():
    pytest.importorskip("hexaly.optimizer")
    from examples.sdk.hexaly_study.hexaly_backend import solve_hexaly

    model = flexible_jobs([[[(0, 2), (1, 1)], [(0, 1)]], [[(0, 2)]]], 2)
    wrapper = Data(model, "flexible-job-shop-problem-fjsp", structured_disjunctive=True)
    trace = Trace(wrapper, time.monotonic())
    seed = model.construct(Budget.seconds(1))
    status, _ = solve_hexaly(wrapper, Budget.seconds(3), seed, trace, 0)
    assert status in ("FEASIBLE", "OPTIMAL") and trace.best == 3
    assert model.evaluate(trace.solution) == 3
