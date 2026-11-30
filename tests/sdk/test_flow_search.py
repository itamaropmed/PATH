import itertools
import random
from types import SimpleNamespace

from pathopt.budget import Budget
from pathopt.flow_search import FlowInsertionGenerator, completion, flow_points, flow_structure, insert_best
from pathopt.mode_schedule import ModeAdapter
from pathopt.schedule_templates import flow_shop


def test_flow_recurrence_and_insertion_match_independent_schedules():
    data = flow_shop([[2, 1], [1, 2], [3, 2]])
    structure = flow_structure(data)
    for order in itertools.permutations(range(3)):
        assert data.evaluate(flow_points(data, structure, list(order))) == completion(structure[1], order)
    order = insert_best(structure[1], [0, 1], 2, Budget.seconds(1))
    assert completion(structure[1], order) == min(
        completion(structure[1], trial) for trial in ([2, 0, 1], [0, 2, 1], [0, 1, 2])
    )


def test_flow_specialization_refuses_additional_rules():
    data = flow_shop([[2, 1], [1, 2]])
    extra = data.model_copy(update={"precedence": (*data.precedence, ("j0:o1", "j1:o0"))})
    assert flow_structure(extra) is None
    assert flow_structure(data.model_copy(update={"horizon_limit": 4})) is None


def test_flow_generator_only_proposes_valid_solutions():
    data = flow_shop([[2, 1], [1, 2], [3, 2]])
    adapter = ModeAdapter(data)
    ctx = SimpleNamespace(adapter=adapter, incumbent=(), rng=random.Random(4))
    proposals = list(FlowInsertionGenerator().generate(ctx, Budget.seconds(0.02)))
    assert proposals
    for proposal in proposals:
        assert data.evaluate(adapter.reconstruct(None, proposal.paths)) >= 7


def test_flow_portfolio_selects_and_validates_real_bank():
    data = flow_shop([[2, 1], [1, 2]])
    result = data.solve(seconds=1, workers=4, continuous=True, capture_hypergraph=True)
    assert result.solution is not None
    assert data.evaluate(result.solution) == 4
    assert not result.errors
    assert result.hypergraph


def test_accelerated_insertion_labels_match_independent_schedules():
    from pathopt.flow_search import insertion_scores

    rng = random.Random(519)
    for jobs in range(1, 8):
        for machines in range(1, 6):
            times = [[rng.randrange(0, 12) for _ in range(machines)] for _ in range(jobs)]
            data = flow_shop(times)
            structure = flow_structure(data)
            order = list(range(jobs))
            rng.shuffle(order)
            job = order.pop()
            scores = insertion_scores(times, order, job, Budget.seconds(1))
            expected = [
                data.evaluate(flow_points(data, structure, order[:i] + [job] + order[i:]))
                for i in range(jobs)
            ]
            assert scores == expected


def test_accelerated_insertion_honors_cancellation():
    import threading

    import pytest

    from pathopt.errors import BudgetExpired
    from pathopt.flow_search import insertion_scores

    cancel = threading.Event()
    cancel.set()
    with pytest.raises(BudgetExpired):
        insertion_scores([[1]], [], 0, Budget.seconds(1, cancelled=cancel))


def test_joint_block_validation_keeps_common_permutation_conflicts():
    from pathopt import PathCandidate

    data = flow_shop([[2, 1], [1, 2]])
    data = data.model_copy(update={"blocks": {"all": tuple(t.id for t in data.tasks)}})
    adapter = ModeAdapter(data)
    # Both machines have non-overlapping tasks, but their job orders disagree.
    points = [(0, 0), (0, 5), (0, 2), (0, 3)]
    candidate = adapter.split(points)[0]
    assert isinstance(candidate, PathCandidate)
    assert "internal permutation violation" in adapter.validate_candidate(None, candidate)
