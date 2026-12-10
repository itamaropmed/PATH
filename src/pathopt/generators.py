from __future__ import annotations

import math
from collections import defaultdict

from .errors import ConfigurationError, UnsupportedFeature
from .selectors import solve_cp
from .search import partition_order, require_operators


class CPSATLNSGenerator:
    """CP-SAT local search over finite domains, or an adapter's native local-model generator."""

    cooperative = True
    native_hook = "generate_local"

    def __init__(self, batch_size=32):
        if batch_size < 1:
            raise ConfigurationError("batch_size must be positive")
        self.batch_size = batch_size
        self.seen = defaultdict(set)
        self.exhausted = False

    def checkpoint_state(self):
        return {"seen": {k: sorted(v) for k, v in self.seen.items()}, "exhausted": self.exhausted}

    def restore_state(self, state):
        self.seen = defaultdict(set, {k: set(v) for k, v in state["seen"].items()})
        self.exhausted = state["exhausted"]

    def generate(self, context, budget):
        adapter, problem = context.adapter, context.problem
        native = getattr(adapter, self.native_hook, None)
        if callable(native):
            yield from native(context, budget)
            return
        if not callable(getattr(adapter, "catalog", None)):
            raise UnsupportedFeature(f"generator needs catalog() or {self.native_hook}()")

        produced = 0
        while not budget.expired and produced < self.batch_size:
            progress = False
            for partition in partition_order(context):
                if budget.expired or produced >= self.batch_size:
                    break
                choices = [
                    p
                    for p in adapter.catalog(problem, partition)
                    if p.id not in self.seen[partition] and context.valid(p)
                ]
                if not choices:
                    continue
                progress = True
                p = self._choose(choices, context, budget)
                if p is not None:
                    self.seen[partition].add(p.id)
                    produced += 1
                    yield p
            if not progress:
                self.exhausted = True
                break

    def _choose(self, choices, context, budget):
        from ortools.sat.python import cp_model

        m = cp_model.CpModel()
        vs = [m.new_bool_var(str(i)) for i in range(len(choices))]
        m.add_exactly_one(vs)
        # Local ranks guide generation; every global rule remains the selector's responsibility.
        ranks = {rank: i for i, rank in enumerate(sorted({context.rank(p) for p in choices}))}
        m.maximize(sum(ranks[context.rank(p)] * v for p, v in zip(choices, vs)))
        solver, status = solve_cp(m, budget.child(min(0.1, budget.remaining)), context.rng.randrange(2**30))
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return next(p for p, v in zip(choices, vs) if solver.value(v))
        return None


class MILPGenerator(CPSATLNSGenerator):
    """MILP finite-domain harvesting or a domain's generate_milp_local hook."""

    native_hook = "generate_milp_local"

    def __init__(self, backend="SCIP", batch_size=32):
        super().__init__(batch_size=batch_size)
        self.backend = backend

    def _choose(self, choices, context, budget):
        from .milp import MILPCompilation, solve_milp

        c = MILPCompilation(context.problem, choices, self.backend)
        m = c.model
        if not m.SetNumThreads(budget.workers):
            raise UnsupportedFeature("MILP generator cannot honor the worker allowance")
        m.Add(m.Sum(c.choices) == 1)
        ranks = {rank: i for i, rank in enumerate(sorted({context.rank(p) for p in choices}))}
        m.Maximize(m.Sum(ranks[context.rank(p)] * v for p, v in zip(choices, c.choices)))
        status = solve_milp(m, budget.child(min(0.1, budget.remaining)))
        if status in (m.OPTIMAL, m.FEASIBLE):
            return next(p for p, v in zip(choices, c.choices) if v.solution_value() > 0.5)
        return None


class GeneticGenerator:
    cooperative = True

    def __init__(self, population_size=16, mutation_rate=0.25, batch_size=64):
        if population_size < 2 or not 0 <= mutation_rate <= 1 or batch_size < 1:
            raise ConfigurationError("invalid GA configuration")
        self.size, self.rate, self.batch_size = population_size, mutation_rate, batch_size
        self.populations = defaultdict(list)

    def checkpoint_state(self):
        return {k: [p.model_dump(mode="json") for p in v] for k, v in self.populations.items()}

    def restore_state(self, state):
        from .models import PathCandidate

        self.populations = defaultdict(
            list, {k: [PathCandidate.model_validate(p) for p in v] for k, v in state.items()}
        )

    def generate(self, context, budget):
        a, p, rng = context.adapter, context.problem, context.rng
        require_operators(a, "random_candidate", "mutate", "repair", "crossover")
        partitions = partition_order(context)
        for i in range(self.batch_size):
            if budget.expired:
                break
            key = partitions[i % len(partitions)]
            pop = self.populations[key]
            if len(pop) < 2:
                child = a.random_candidate(p, key, rng)
            else:
                parent = lambda: max(rng.sample(pop, min(3, len(pop))), key=context.rank)
                child = a.crossover(p, parent(), parent(), rng)
                if rng.random() < self.rate:
                    child = a.mutate(p, child, rng)
            child = a.repair(p, child, rng)
            if child is not None and context.valid(child):
                by_id = {x.id: x for x in [*pop, child]}
                self.populations[key] = sorted(by_id.values(), key=context.rank, reverse=True)[: self.size]
                yield child


class SimulatedAnnealingGenerator:
    cooperative = True

    def __init__(self, temperature=1.0, cooling=0.98, batch_size=64, minimum_temperature=1e-6):
        if temperature <= 0 or not 0 < cooling <= 1 or batch_size < 1 or minimum_temperature <= 0:
            raise ConfigurationError("invalid SA configuration")
        self.temperature, self.cooling = temperature, cooling
        self.batch_size, self.minimum_temperature = batch_size, minimum_temperature
        self.current = {}

    def checkpoint_state(self):
        return {
            "temperature": self.temperature,
            "current": {k: p.model_dump(mode="json") for k, p in self.current.items()},
        }

    def restore_state(self, state):
        from .models import PathCandidate

        self.temperature = state["temperature"]
        self.current = {k: PathCandidate.model_validate(p) for k, p in state["current"].items()}

    def generate(self, context, budget):
        a, p, rng = context.adapter, context.problem, context.rng
        require_operators(a, "random_candidate", "mutate", "repair")
        partitions = partition_order(context)
        for i in range(self.batch_size):
            if budget.expired:
                break
            key = partitions[i % len(partitions)]
            old = self.current.get(key) or a.random_candidate(p, key, rng)
            child = a.repair(p, a.mutate(p, old, rng), rng)
            if child is not None and context.valid(child):
                delta = context.delta(child, old)
                if delta >= 0 or rng.random() < math.exp(max(-745, delta / self.temperature)):
                    self.current[key] = child
                yield child
            self.temperature = max(self.minimum_temperature, self.temperature * self.cooling)
