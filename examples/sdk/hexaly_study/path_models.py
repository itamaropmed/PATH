"""Domain path-bank adapters for the comparison, using the public PATH SDK orchestration."""

from __future__ import annotations

import math
from collections import defaultdict

from ortools.sat.python import cp_model

from pathopt import KPISpec, ObjectiveSpec, PathCandidate, ProblemSpec, SelectionResult
from pathopt.errors import BudgetExpired
from pathopt.selectors import solve_cp

from .models import SURVIVAL_SCALE, aircraft_model, batch_bank_model, solve_model


class Adapter:
    version = "1"

    def __init__(self, data, seed):
        self.data, self.seed = data, seed

    def validate_problem(self, problem):
        if not problem.partitions:
            raise ValueError("empty decomposition")

    def path(self, key, value):
        d = self.data
        key = int(key)
        if d.family == "advertising":
            slots = tuple(sorted(value))
            q = math.prod(1 - d.probability[s][key] for s in slots)
            return PathCandidate(
                partition=str(key),
                tasks=tuple(str(s) for s in slots),
                metrics={"profit": d.values[key] * (1 - q)},
                payload={"slots": list(slots)},
            )
        if d.family == "aircraft":
            cost = (
                d.early[key] * max(0, d.target[key] - value) + d.late[key] * max(0, value - d.target[key])
            ) / d.scale
            return PathCandidate(
                partition=str(key), tasks=(str(key),), metrics={"cost": cost}, payload={"time": value}
            )
        return PathCandidate(
            partition=str(key),
            tasks=tuple(str(t) for g in value for t in g),
            payload={"batches": [list(g) for g in value]},
        )

    def split(self, solution):
        d = self.data
        if d.family == "advertising":
            groups = [[] for _ in range(d.m)]
            for s, a in enumerate(solution):
                groups[a].append(s)
            return tuple(self.path(a, g) for a, g in enumerate(groups))
        return tuple(self.path(i, value) for i, value in enumerate(solution))

    def reconstruct(self, problem, selected):
        d = self.data
        if d.family == "advertising":
            choices = [None] * d.n
            for p in selected:
                for s in p.payload["slots"]:
                    if choices[s] is not None:
                        raise ValueError("slot assigned twice")
                    choices[s] = int(p.partition)
            return choices
        field = "time" if d.family == "aircraft" else "batches"
        return [p.payload[field] for p in sorted(selected, key=lambda p: int(p.partition))]

    def validate_candidate(self, problem, path):
        d = self.data
        try:
            key = int(path.partition)
            if path.partition not in problem.partitions:
                raise ValueError("unknown partition")
            if d.family == "advertising":
                value = path.payload["slots"]
                if len(set(value)) != len(value) or any(
                    type(s) is not int or not 0 <= s < d.n for s in value
                ):
                    raise ValueError("bad slots")
            elif d.family == "aircraft":
                value = path.payload["time"]
                if type(value) is not int or not d.earliest[key] <= value <= d.latest[key]:
                    raise ValueError("bad landing time")
            else:
                value = path.payload["batches"]
                covered = [t for g in value for t in g]
                if sorted(covered) != [t for t in range(d.n) if d.resource[t] == key]:
                    raise ValueError("missing/duplicate resource task")
                for g in value:
                    if (
                        not g
                        or len(g) > d.capacities[key]
                        or len({(d.types[t], d.duration[t]) for t in g}) != 1
                    ):
                        raise ValueError("incompatible simultaneous batch")
            expected = self.path(key, value)
            if expected.model_dump() != path.model_dump():
                raise ValueError("candidate metric/decision mismatch")
            return []
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            return [str(exc)]

    def validate_solution(self, problem, selected, budget):
        budget.check()
        try:
            self.data.evaluate(self.reconstruct(problem, selected))
        except (ValueError, TypeError, IndexError) as exc:
            return [str(exc)]
        budget.check()
        return []

    def candidate_score(self, problem, path):
        if self.data.family == "advertising":
            return path.metrics["profit"]
        if self.data.family == "aircraft":
            return -path.metrics["cost"]
        return -sum(self.data.duration[g[0]] for g in path.payload["batches"])


class BatchMetric:
    def __init__(self, adapter):
        self.adapter = adapter

    def evaluate(self, problem, selected, parameters):
        return self.adapter.data.evaluate(self.adapter.reconstruct(problem, selected))


class Generator:
    cooperative = True

    def __init__(self):
        self.seeded = False
        self.round = 0

    def generate(self, ctx, budget):
        adapter = ctx.adapter
        d = adapter.data
        if not self.seeded:
            self.seeded = True
            if adapter.seed is not None:
                yield from adapter.split(adapter.seed)
                return
        self.round += 1
        if d.family == "advertising":
            plan = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else list(adapter.seed)
            # Reconstruct and optimize complete assignments; decompose all ad subsets into bank columns.
            order = list(range(d.n))
            ctx.rng.shuffle(order)
            if self.round % 3 == 0:
                plan = [ctx.rng.randrange(d.m) for _ in range(d.n)]
            for _ in range(2):
                for s in order:
                    if budget.expired:
                        break
                    survival = [1.0] * d.m
                    for j, a in enumerate(plan):
                        if j != s:
                            survival[a] *= 1 - d.probability[j][a]
                    profits = [d.values[a] * survival[a] * d.probability[s][a] for a in range(d.m)]
                    # Occasional perturbation explores beyond a single coordinate-local optimum.
                    if self.round % 4 == 0 and ctx.rng.random() < 0.1:
                        choices = sorted(range(d.m), key=lambda a: profits[a], reverse=True)[:5]
                        plan[s] = ctx.rng.choice(choices)
                    else:
                        plan[s] = max(range(d.m), key=lambda a: profits[a])
                if budget.expired:
                    break
                ctx.rng.shuffle(order)
            yield from adapter.split(plan)
        elif d.family == "aircraft":
            incumbent = {int(p.partition): p.payload["time"] for p in ctx.incumbent}
            bank_times = defaultdict(list)
            for p in ctx.bank:
                bank_times[int(p.partition)].append(p.payload["time"])
            for i in range(d.n):
                if budget.expired:
                    break
                if self.round == 1:
                    values = [d.target[i], d.earliest[i], d.latest[i]]
                else:
                    center = incumbent.get(i, d.target[i])
                    values = [
                        center + ctx.rng.choice([-20, -10, -5, -2, -1, 1, 2, 5, 10, 20]),
                        ctx.rng.randint(d.earliest[i], d.latest[i]),
                    ]
                for value in values:
                    if d.earliest[i] <= value <= d.latest[i]:
                        yield adapter.path(i, value)
        else:
            for resource in range(d.m):
                tasks = [i for i in range(d.n) if d.resource[i] == resource]
                ctx.rng.shuffle(tasks)
                groups = []
                for task in tasks:
                    if (
                        groups
                        and ctx.rng.random() < 0.8
                        and len(groups[-1]) < d.capacities[resource]
                        and (d.types[task], d.duration[task])
                        == (d.types[groups[-1][0]], d.duration[groups[-1][0]])
                    ):
                        groups[-1].append(task)
                    else:
                        groups.append([task])
                yield adapter.path(resource, groups)


class Selector:
    cooperative = True

    def validate_capabilities(self, problem, registry):
        pass

    def solve(self, ctx, bank, budget, warm_start=()):
        d = ctx.adapter.data
        try:
            if d.family == "advertising":
                model = cp_model.CpModel()
                vs = [model.new_bool_var(f"column_{i}") for i in range(len(bank))]
                partitions = defaultdict(list)
                slots = defaultdict(list)
                for p, v in zip(bank, vs):
                    partitions[p.partition].append(v)
                    for s in p.payload["slots"]:
                        slots[s].append(v)
                for key in ctx.problem.partitions:
                    if key not in partitions:
                        return SelectionResult(status="INFEASIBLE_RESTRICTED_BANK")
                    model.add_exactly_one(partitions[key])
                for s in range(d.n):
                    model.add_exactly_one(slots[s])
                model.maximize(sum(round(p.metrics["profit"] * SURVIVAL_SCALE) * v for p, v in zip(bank, vs)))
                ids = {p.id for p in warm_start}
                for p, v in zip(bank, vs):
                    model.add_hint(v, int(p.id in ids))
                solver, status = solve_cp(model, budget, ctx.rng.randrange(2**30))
                selected = (
                    tuple(p for p, v in zip(bank, vs) if solver.value(v))
                    if status in (cp_model.FEASIBLE, cp_model.OPTIMAL)
                    else ()
                )
            elif d.family == "aircraft":
                allowed = [[] for _ in range(d.n)]
                for p in bank:
                    allowed[int(p.partition)].append(p.payload["time"])
                if any(not row for row in allowed):
                    return SelectionResult(status="INFEASIBLE_RESTRICTED_BANK")
                seed = ctx.adapter.reconstruct(ctx.problem, warm_start) if warm_start else ctx.adapter.seed
                model, decode, _ = aircraft_model(d, budget, seed, allowed)
                solver, status, solution = solve_model(model, decode, budget, ctx.rng.randrange(2**30))
                lookup = {(int(p.partition), p.payload["time"]): p for p in bank}
                selected = (
                    tuple(lookup[(i, t)] for i, t in enumerate(solution)) if solution is not None else ()
                )
            else:
                model, decode, _ = batch_bank_model(d, bank, budget)
                if model is None:
                    return SelectionResult(status="INFEASIBLE_RESTRICTED_BANK")
                solver, status, selected = solve_model(model, decode, budget, ctx.rng.randrange(2**30))
                selected = selected or ()
            return SelectionResult(
                selected=selected,
                status="INFEASIBLE_RESTRICTED_BANK"
                if status == cp_model.INFEASIBLE
                else solver.status_name(status),
                phase_optimal=(status == cp_model.OPTIMAL and d.family != "advertising",),
                proof_scope="bank" if status == cp_model.OPTIMAL and d.family != "advertising" else "none",
            )
        except BudgetExpired:
            return SelectionResult(status="UNKNOWN")


def problem_for(data, seed, registry, instance_hash):
    adapter = Adapter(data, seed)
    registry.register("adapter", "hexaly_study", adapter)
    registry.register("generator", "study_columns", Generator)
    registry.register("selector", "study_master", Selector)
    if data.family == "batch":
        registry.register("metric", "study_makespan", BatchMetric(adapter))
        kpi = KPISpec(id="makespan", role="penalty", scope="global", plugin="study_makespan")
    else:
        kpi = KPISpec(
            id="profit" if data.family == "advertising" else "cost",
            role="gain" if data.family == "advertising" else "penalty",
        )
    partitions = tuple(str(i) for i in range(data.n if data.family == "aircraft" else data.m))
    return ProblemSpec(
        id=instance_hash[:12],
        family="hexaly-study:" + data.family,
        adapter="hexaly_study",
        partitions=partitions,
        objective=ObjectiveSpec(kpis=(kpi,)),
        data={"instance_sha256": instance_hash},
    ), adapter
