import copy
import itertools

import pytest

from pathopt import Model, PluginSpec, SolutionProposal
from pathopt.errors import ConfigurationError
from pathopt.model_structured import StructuredCycleGenerator


def test_adaptive_cycles_respect_other_hard_rules_and_match_tiny_oracle(tmp_path):
    m = Model(cp_presolve=False, candidate_ranking="neutral")
    x = [m.int_var(0, 2, name=f"x{i}") for i in range(4)]
    m.global_cardinality(x, [1, 1, 2])
    m.constraint(x[0] != x[1])
    m.minimize(m.window_excess(x, window=2, capacity=2) + 2 * x[0])

    def seed(ctx, budget):
        yield SolutionProposal(paths=ctx.adapter.split([2, 1, 2, 0]))

    m.register_generator("seed", seed, cooperative=True, stateless=True)
    config = ["seed", PluginSpec(name="structured_cycles", parameters={"max_cycle": 4})]
    checkpoint = str(tmp_path / "cycles.json")
    first = m.solve(seconds=1, generators=config, checkpoint_path=checkpoint)
    second = m.solve(seconds=0.5, generators=config, resume_from=checkpoint)
    target = min(
        sum(max(0, p[i] + p[i + 1] - 2) for i in range(3)) + 2 * p[0]
        for p in itertools.product(range(3), repeat=4)
        if [p.count(i) for i in range(3)] == [1, 1, 2] and p[0] != p[1]
    )
    assert not first.errors and not second.errors and first.objective == second.objective == target


def test_structured_cycle_state_validation_is_transactional():
    generator = StructuredCycleGenerator()
    before = generator.checkpoint_state()
    bad = copy.deepcopy(before)
    bad["accepted"]["2"] = 1
    with pytest.raises(ConfigurationError):
        generator.restore_state(bad)
    assert generator.checkpoint_state() == before
    for config in ({"max_cycle": 1}, {"max_cycle": True}, {"temperature": float("nan")}):
        with pytest.raises(ConfigurationError):
            StructuredCycleGenerator(**config)


def test_all_different_cycles_and_other_global_rules():
    m = Model(cp_presolve=False)
    x = [m.int_var(0, 3, name=f"x{i}") for i in range(4)]
    m.all_different(x)
    m.constraint(x[0] + x[1] <= 4)
    m.minimize(3 * x[0] + 2 * x[1] + x[2])

    def seed(ctx, budget):
        yield SolutionProposal(paths=ctx.adapter.split([3, 1, 2, 0]))

    m.register_generator("seed", seed, cooperative=True, stateless=True)
    r = m.solve(seconds=1, generators=["seed", "structured"])
    target = min(3 * p[0] + 2 * p[1] + p[2] for p in itertools.permutations(range(4)) if p[0] + p[1] <= 4)
    assert not r.errors and r.objective == target


def test_unsupported_structure_is_not_silently_dropped():
    m = Model()
    x = m.bool_var(name="x")
    m.minimize(x)
    with pytest.raises(ConfigurationError, match="structured cycles need"):
        m.solve(seconds=0.2, generators=["structured"])
