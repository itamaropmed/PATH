"""Controlled allocation ablation, NOT a wall-clock solver benchmark.

Thirty equal generator turns; one producer emits novel but useless candidates,
the other emits one increasingly valuable candidate. Exact bank selection and
independent validation determine feedback. No private input or vendor code.
"""

import json
import random

from pathopt import (
    IncumbentFeedback,
    KPISpec,
    ObjectiveSpec,
    PathBank,
    PathCandidate,
    ProblemSpec,
    default_registry,
)
from pathopt.budget import Budget
from pathopt.evaluation import better, evaluate, validate_selection
from pathopt.protocols import SearchContext
from pathopt.search import PortfolioGenerator
from pathopt.selectors import EnumeratingSelector


class Producer:
    cooperative = True

    def __init__(self, kind):
        self.kind, self.turn = kind, 0

    def generate(self, ctx, budget):
        paths = [p for p in ctx.adapter.catalog(ctx.problem) if p.payload["kind"] == self.kind]
        count = 4 if self.kind == "noise" else 1
        start = self.turn * count
        self.turn += 1
        for path in paths[start : start + count]:
            budget.check()
            yield path


def experiment(mode, turns=30):
    paths = [
        PathCandidate(partition="p", payload={"kind": "noise", "i": i}, metrics={"gain": 0})
        for i in range(4 * turns)
    ]
    paths += [
        PathCandidate(partition="p", payload={"kind": "useful", "i": i}, metrics={"gain": i + 1})
        for i in range(turns)
    ]
    problem = ProblemSpec(
        id="controlled-credit",
        family="synthetic",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="gain"),)),
        data={"candidates": [p.model_dump() for p in paths]},
    )
    registry = default_registry()
    registry.register("generator", "noise", lambda: Producer("noise"))
    registry.register("generator", "useful", lambda: Producer("useful"))
    adapter = registry.adapter_for_run("finite")
    adapter.validate_problem(problem)
    ctx = SearchContext(problem, adapter, registry, random.Random(0))
    generator = PortfolioGenerator(strategies=[{"name": "noise"}, {"name": "useful"}], reward_mode=mode)
    bank, selector = PathBank(problem.partitions, len(paths)), EnumeratingSelector()
    incumbent, report = (), None
    for _ in range(turns):
        ctx.bank, ctx.incumbent = bank.candidates, incumbent
        for candidate in generator.generate(ctx, Budget.seconds(1)):
            bank.admit(candidate, ctx.valid, lambda p: p.metrics["gain"])
        selected = selector.solve(ctx, bank.candidates, Budget.seconds(1), incumbent).selected
        assert not validate_selection(problem, selected, adapter, registry, Budget.seconds(1))
        value = evaluate(problem, selected, registry)
        if better(value, report):
            event = IncumbentFeedback(
                0,
                tuple(p.id for p in selected),
                tuple(p.id for p in incumbent),
                value.phase_values,
                report.phase_values if report else (),
            )
            incumbent, report = selected, value
            bank.protect(incumbent)
            generator.observe_incumbent(event)
    return {
        "mode": mode,
        "turns": turns,
        "objective": report.value,
        "generator_turns": generator.trials,
        "bank_size": bank.active,
        "credit": generator.rewards,
    }


if __name__ == "__main__":
    results = [experiment(mode) for mode in ("novelty", "incumbent")]
    assert results[1]["objective"] > results[0]["objective"]
    print(
        json.dumps(
            {
                "scope": "Synthetic equal-turn allocation demonstration, not Hexaly/CP-SAT comparison",
                "results": results,
            },
            indent=2,
        )
    )
