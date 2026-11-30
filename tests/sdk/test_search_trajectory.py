import random
import time

import pytest

from examples.sdk.hexaly_study.mode_campaign import CampaignTrace, Data
from examples.sdk.hexaly_study.trajectory import describe, kendall_distance
from pathopt.flow_search import flow_points, flow_structure
from pathopt.schedule_templates import flow_shop


def test_order_distance_matches_pairwise_oracle():
    rng = random.Random(7)
    for n in range(1, 30):
        a, b = list(range(n)), list(range(n))
        rng.shuffle(a)
        rng.shuffle(b)
        positions = {v: i for i, v in enumerate(a)}
        expected = sum(positions[b[i]] > positions[b[j]] for i in range(n) for j in range(i + 1, n))
        assert kendall_distance(a, b) == expected
    with pytest.raises(ValueError):
        kendall_distance([0, 0], [0, 1])


def test_observations_record_real_improvements_not_duplicate_callbacks():
    model = flow_shop([[2, 1], [1, 2]])
    trace = CampaignTrace(Data(model, "flow-shop-problem"), time.monotonic())
    structure = flow_structure(model)
    trace.record(flow_points(model, structure, [0, 1]), "common_seed")
    trace.record(flow_points(model, structure, [1, 0]), "solver")
    trace.record(flow_points(model, structure, [1, 0]), "solver")
    assert len(trace.observed_incumbents) == 2
    assert trace.observed_incumbents[-1]["order_distance"] == 1
    row = {
        "method": "test",
        "seed": 0,
        "budget_s": 1,
        "trace": trace.events,
        "observed_incumbents": trace.observed_incumbents,
    }
    description = describe(row, reference=4)
    assert description["score_at_budget"] == 4
    assert description["observed_improvements"] == 1
    assert description["retained_distinct_incumbent_orders"] == 2
    row["trace"].append({"seconds": 2, "objective": 0, "source": "late"})
    assert describe(row, reference=0)["time_to_reference_s"] is None
