"""A restricted-bank proof can be reused only while the candidate bank is unchanged."""

import pytest

from pathopt import (
    KPISpec,
    ObjectiveSpec,
    Optimizer,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SolveConfig,
    default_registry,
)
from pathopt.selectors import EnumeratingSelector


class Producer:
    cooperative = True
    stateless = True

    def __init__(self, gradual=False):
        self.round, self.gradual = 0, gradual

    def generate(self, ctx, budget):
        paths = list(ctx.adapter.catalog(ctx.problem))
        if self.gradual and self.round < len(paths):
            yield paths[self.round]
        elif self.round == 0:
            yield from paths
        self.round += 1


class CountingSelector(EnumeratingSelector):
    def __init__(self, prove=True):
        super().__init__()
        self.calls, self.prove = 0, prove

    def solve(self, *args, **kwargs):
        self.calls += 1
        result = super().solve(*args, **kwargs)
        return result if self.prove else result.model_copy(update={"proof_scope": "none"})


@pytest.mark.parametrize("gradual,prove,expected", [(False, True, 1), (True, True, 3), (False, False, None)])
def test_reuse_only_completed_proof_and_unchanged_bank(gradual, prove, expected):
    paths = [PathCandidate(partition="p", payload={"v": v}, metrics={"gain": v}) for v in (0, 5, 10)]
    p = ProblemSpec(
        id="selection-cache",
        family="test",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="gain"),)),
        data={"candidates": [x.model_dump() for x in paths]},
    )
    selector = CountingSelector(prove)
    registry = (
        default_registry()
        .register("generator", "produce", Producer)
        .register("selector", "count", lambda: selector)
    )
    result = Optimizer(registry).solve(
        p,
        SolveConfig(
            time_limit_s=0.3,
            alpha=3,
            generators=(PluginSpec(name="produce", parameters={"gradual": gradual}),),
            selector=PluginSpec(name="count"),
        ),
        full_budget=True,
    )
    assert not result.errors and result.objective.value == 10
    if expected is not None:
        assert selector.calls == expected
        assert result.diagnostics["unchanged_bank_selection_skips"] > 0
        assert result.proof_scope == "bank"
    else:
        assert selector.calls > 1
        assert result.diagnostics["unchanged_bank_selection_skips"] == 0
        assert result.proof_scope == "none"
