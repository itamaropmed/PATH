"""Optional licensed tests; pure model construction is not license evidence."""

import itertools
import os
import time

import pytest

from pathopt.budget import Budget
from examples.sdk.hexaly_study.data import Advertising, Aircraft, Batch
from examples.sdk.hexaly_study.hexaly_backend import solve_hexaly
from examples.sdk.hexaly_study.models import Trace, greedy


@pytest.mark.skipif(
    not os.environ.get("PATHOPT_TEST_HEXALY"), reason="requires explicit local Hexaly license opt-in"
)
@pytest.mark.parametrize("family", ["advertising", "aircraft", "batch"])
def test_hexaly_matches_tiny_independent_oracles(family):
    pytest.importorskip("hexaly.optimizer")
    if family == "advertising":
        data = Advertising(3, 2, [10, 12], [[0.8, 0.4], [0.2, 0.8], [0.6, 0.5]])
        optimum = max(data.evaluate(list(v)) for v in itertools.product(range(2), repeat=3))
    elif family == "aircraft":
        data = Aircraft(2, [0, 0], [2, 2], [6, 6], [1, 1], [2, 2], [[0, 2], [3, 0]], 1)
        values = []
        for times in itertools.product(range(7), repeat=2):
            try:
                values.append(data.evaluate(list(times)))
            except ValueError:
                pass
        optimum = min(values)
    else:
        data = Batch(3, 1, [2], [0, 0, 0], [0, 0, 0], [3, 3, 3], [[], [], []])
        optimum = 6
    trace = Trace(data, time.monotonic())
    status, proof = solve_hexaly(data, Budget.seconds(2), greedy(data), trace, 0)
    assert trace.best == pytest.approx(optimum, abs=1e-8)
    assert trace.solution is not None
    assert status in ("FEASIBLE", "OPTIMAL")
    assert data.evaluate(trace.solution) == pytest.approx(optimum)


def test_license_guard_obeys_waiting_budget(tmp_path):
    from examples.sdk.hexaly_study.hexaly_backend import license_token
    from pathopt.errors import BudgetExpired
    import threading

    failures = []

    def waiter():
        try:
            with license_token(Budget.seconds(0.05)):
                failures.append("unexpected acquisition")
        except BudgetExpired:
            pass

    with license_token(Budget.seconds(1)):
        worker = threading.Thread(target=waiter)
        worker.start()
        worker.join(timeout=1)
        assert not worker.is_alive()
    assert failures == []
