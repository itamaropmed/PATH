"""Validated job-shop models and coordinated complete-schedule PATH operators."""

from __future__ import annotations

import itertools
import json
import math
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ortools.linear_solver import pywraplp
from ortools.sat.python import cp_model

from pathopt import KPISpec, ObjectiveSpec, PathCandidate, ProblemSpec, SelectionResult, SolutionProposal
from pathopt.errors import BudgetExpired

from .models import aircraft_model, solve_model


@dataclass
class JobShop:
    jobs: list
    m: int
    family: str = "jobshop"

    def __post_init__(self):
        self.durations = []
        self.resource = []
        self.precedence = []
        for job in self.jobs:
            previous = None
            for resource, duration in job:
                if (
                    type(resource) is not int
                    or not 0 <= resource < self.m
                    or type(duration) is not int
                    or duration <= 0
                ):
                    raise ValueError("invalid operation")
                i = len(self.durations)
                self.durations.append(duration)
                self.resource.append(resource)
                if previous is not None:
                    self.precedence.append((previous, i))
                previous = i
        self.n = len(self.durations)
        if not self.n:
            raise ValueError("empty job shop")

    def evaluate(self, orders):
        if len(orders) != self.m:
            raise ValueError("missing machine")
        covered = []
        edges = set(self.precedence)
        for m, order in enumerate(orders):
            if any(type(i) is not int or not 0 <= i < self.n or self.resource[i] != m for i in order):
                raise ValueError("invalid machine operation")
            covered += list(order)
            edges.update(itertools.pairwise(order))
        if sorted(covered) != list(range(self.n)):
            raise ValueError("duplicate/missing operation")
        adjacency = [[] for _ in range(self.n)]
        degree = [0] * self.n
        starts = [0] * self.n
        for a, b in edges:
            adjacency[a].append(b)
            degree[b] += 1
        ready = [i for i, v in enumerate(degree) if not v]
        count = 0
        for i in ready:
            count += 1
            for j in adjacency[i]:
                starts[j] = max(starts[j], starts[i] + self.durations[i])
                degree[j] -= 1
                if not degree[j]:
                    ready.append(j)
        if count != self.n:
            raise ValueError("cyclic schedule")
        return max(s + d for s, d in zip(starts, self.durations))


def load_jobshop(path):
    d = json.loads(Path(path).read_text())
    return JobShop(d["jobs"], d["machines"])


def greedy_jobshop(d):
    offsets = []
    off = 0
    for job in d.jobs:
        offsets.append(off)
        off += len(job)
    progress = [0] * len(d.jobs)
    job_end = [0] * len(d.jobs)
    machine_end = [0] * d.m
    orders = [[] for _ in range(d.m)]
    while sum(progress) < d.n:
        choices = []
        for j, job in enumerate(d.jobs):
            if progress[j] < len(job):
                m, duration = job[progress[j]]
                start = max(job_end[j], machine_end[m])
                choices.append((start + duration, start, j, m))
        end, start, j, m = min(choices)
        orders[m].append(offsets[j] + progress[j])
        progress[j] += 1
        job_end[j] = end
        machine_end[m] = end
    d.evaluate(orders)
    return orders


def jobshop_model(d, budget, seed, bank=None):
    model = cp_model.CpModel()
    horizon = sum(d.durations)
    starts = [model.new_int_var(0, horizon - v, f"s_{i}") for i, v in enumerate(d.durations)]
    for a, b in d.precedence:
        model.add(starts[b] >= starts[a] + d.durations[a])
    choices = []
    if bank is None:
        for m in range(d.m):
            budget.check()
            intervals = [
                model.new_fixed_size_interval_var(starts[i], d.durations[i], f"i_{i}")
                for i in range(d.n)
                if d.resource[i] == m
            ]
            model.add_no_overlap(intervals)
    else:
        for k, p in enumerate(bank):
            v = model.new_bool_var(f"column_{k}")
            choices.append(v)
            for a, b in zip(p.payload["order"], p.payload["order"][1:]):
                model.add(starts[b] >= starts[a] + d.durations[a]).only_enforce_if(v)
        for m in range(d.m):
            model.add_exactly_one(v for v, p in zip(choices, bank) if p.partition == str(m))
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, [s + v for s, v in zip(starts, d.durations)])
    model.add(
        makespan
        >= max(
            max(sum(v for _, v in job) for job in d.jobs),
            max(sum(v for v, r in zip(d.durations, d.resource) if r == m) for m in range(d.m)),
        )
    )
    model.minimize(makespan)
    if seed is not None:
        # Warm hints on machine order are constraints only in the bank model;
        # start hints are derived by a deterministic earliest-start decode.
        times = earliest_starts(d, seed)
        for s, t in zip(starts, times):
            model.add_hint(s, t)
        model.add_hint(makespan, d.evaluate(seed))

    def decode(solver):
        if bank is not None:
            return tuple(p for p, v in zip(bank, choices) if solver.value(v))
        return [
            sorted([i for i in range(d.n) if d.resource[i] == m], key=lambda i: (solver.value(starts[i]), i))
            for m in range(d.m)
        ]

    return model, decode, 1


def earliest_starts(d, orders):
    edges = set(d.precedence)
    for o in orders:
        edges.update(itertools.pairwise(o))
    starts = [0] * d.n
    for _ in range(d.n):
        changed = False
        for a, b in edges:
            v = starts[a] + d.durations[a]
            if v > starts[b]:
                starts[b] = v
                changed = True
        if not changed:
            break
    return starts


def strengthened_aircraft(d, budget, seed):
    model, decode, scale = aircraft_model(d, budget, seed)
    # Valid unary-resource relaxation: every later aircraft must be separated by
    # at least the minimum outgoing separation of its predecessor, even with
    # non-triangular pair-specific separation matrices. Full all-pair rules stay.
    by_name = {model.proto.variables[i].name: i for i in range(len(model.proto.variables))}
    intervals = []
    for i in range(d.n):
        budget.check()
        t = model.get_int_var_from_proto_index(by_name[f"t_{i}"])
        duration = min(d.separation[i][j] for j in range(d.n) if j != i) if d.n > 1 else 0
        intervals.append(model.new_fixed_size_interval_var(t, duration, f"unary_{i}"))
    model.add_no_overlap(intervals)
    return model, decode, scale


class JobAdapter:
    version = "1"

    def __init__(self, d, seed):
        self.data = d
        self.seed = seed

    def validate_problem(self, p):
        if p.partitions != tuple(map(str, range(self.data.m))):
            raise ValueError("machine partitions disagree with job-shop data")

    def split(self, orders):
        return tuple(
            PathCandidate(partition=str(m), tasks=tuple(map(str, o)), payload={"order": list(o)})
            for m, o in enumerate(orders)
        )

    def reconstruct(self, p, selected):
        return [x.payload["order"] for x in sorted(selected, key=lambda x: int(x.partition))]

    def validate_candidate(self, p, path):
        try:
            m = int(path.partition)
            order = path.payload["order"]
            if sorted(order) != [
                i for i, r in enumerate(self.data.resource) if r == m
            ] or path.tasks != tuple(map(str, order)):
                return ["invalid machine column"]
            if path.metrics or path.usage:
                return ["unexpected column data"]
            return []
        except ValueError, KeyError, TypeError:
            return ["invalid column"]

    def validate_solution(self, p, selected, budget):
        budget.check()
        try:
            self.data.evaluate(self.reconstruct(p, selected))
            return []
        except ValueError as e:
            return [str(e)]

    def candidate_score(self, p, path):
        return 0


class JobMetric:
    def __init__(self, adapter):
        self.adapter = adapter

    def evaluate(self, p, selected, parameters):
        return self.adapter.data.evaluate(self.adapter.reconstruct(p, selected))


class JobGenerator:
    cooperative = True

    def __init__(self, executable=None):
        self.executable = executable or os.environ.get("PATHOPT_JOBSHOP_BIN")
        self.seeded = False
        self.best = None

    def generate(self, ctx, budget):
        adapter = ctx.adapter
        d = adapter.data
        if not self.seeded:
            self.seeded = True
            self.best = adapter.seed
            yield SolutionProposal(paths=adapter.split(self.best))
            return
        if ctx.incumbent:
            incumbent = adapter.reconstruct(ctx.problem, ctx.incumbent)
            if d.evaluate(incumbent) < d.evaluate(self.best):
                self.best = incumbent
        if budget.remaining < 0.03:
            raise BudgetExpired("not enough budget for native launch")
        if not self.executable:
            raise ValueError("PATHOPT_JOBSHOP_BIN is required for native job-shop search")
        request = {
            "durations": d.durations,
            "precedence": d.precedence,
            "orders": self.best,
            "seed": ctx.rng.randrange(2**63),
            "time_limit_ms": max(0, int((budget.remaining * 0.6 - 0.01) * 1000)),
        }
        budget.check()
        process = subprocess.Popen(
            [self.executable],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            output, error = process.communicate(
                json.dumps(request), timeout=max(0.001, budget.remaining * 0.8)
            )
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise BudgetExpired("native generation deadline") from None
        except BaseException:
            process.kill()
            process.communicate()
            raise
        if process.returncode:
            raise ValueError(error[:300])
        response = json.loads(output)
        for entry in response["improvements"]:
            orders = entry["orders"]
            score = d.evaluate(orders)
            if score < d.evaluate(self.best):
                self.best = orders
        yield SolutionProposal(paths=adapter.split(self.best))


class JobSelector:
    cooperative = True

    def validate_capabilities(self, p, r):
        pass

    def solve(self, ctx, bank, budget, warm_start=()):
        d = ctx.adapter.data
        warm = ctx.adapter.reconstruct(ctx.problem, warm_start) if warm_start else ctx.adapter.seed
        model, decode, _ = jobshop_model(d, budget, warm, bank)
        solver, status, selected = solve_model(model, decode, budget, ctx.rng.randrange(2**30))
        return SelectionResult(
            selected=selected or (),
            status=solver.status_name(status),
            phase_optimal=(status == cp_model.OPTIMAL,),
            proof_scope="bank" if status == cp_model.OPTIMAL else "none",
        )


def job_problem(d, seed, registry, identity):
    adapter = JobAdapter(d, seed)
    registry.register("adapter", "job_study", adapter)
    registry.register("metric", "job_makespan", JobMetric(adapter))
    registry.register("generator", "study_columns", JobGenerator)
    registry.register("selector", "study_master", JobSelector)
    return ProblemSpec(
        id=identity,
        family="jobshop",
        adapter="job_study",
        partitions=tuple(map(str, range(d.m))),
        objective=ObjectiveSpec(
            kpis=(KPISpec(id="makespan", role="penalty", scope="global", plugin="job_makespan"),)
        ),
    ), adapter


def polish_aircraft(d, order, budget):
    solver = pywraplp.Solver.CreateSolver("GLOP")
    if solver is None:
        return None
    solver.SetTimeLimit(max(1, int(budget.remaining * 1000)))
    times = [solver.NumVar(d.earliest[i], d.latest[i], f"t{i}") for i in range(d.n)]
    obj = solver.Objective()
    for pos, j in enumerate(order):
        budget.check()
        for i in order[:pos]:
            solver.Add(times[j] >= times[i] + d.separation[i][j])
    for i, t in enumerate(times):
        e = solver.NumVar(0, solver.infinity(), f"e{i}")
        l = solver.NumVar(0, solver.infinity(), f"l{i}")
        solver.Add(e >= d.target[i] - t)
        solver.Add(l >= t - d.target[i])
        obj.SetCoefficient(e, d.early[i])
        obj.SetCoefficient(l, d.late[i])
    obj.SetMinimization()
    budget.check()
    solver.SetTimeLimit(max(1, int(budget.remaining * 1000)))
    if solver.Solve() not in (solver.OPTIMAL, solver.FEASIBLE):
        return None
    result = [round(t.solution_value()) for t in times]
    try:
        d.evaluate(result)
        return result
    except ValueError:
        return None


def order_schedule(d, order):
    times = [0] * d.n
    for pos, i in enumerate(order):
        times[i] = max(
            d.earliest[i], max((times[j] + d.separation[j][i] for j in order[:pos]), default=d.earliest[i])
        )
        if times[i] > d.latest[i]:
            return None
    for pos in range(len(order) - 1, -1, -1):
        i = order[pos]
        upper = min(
            d.latest[i], min((times[j] - d.separation[i][j] for j in order[pos + 1 :]), default=d.latest[i])
        )
        times[i] = max(times[i], min(d.target[i], upper))
    return times


class CoordinatedGenerator:
    cooperative = True

    def __init__(self):
        self.seeded = False
        self.best = None
        self.current = None
        self.iterations = 0

    def generate(self, ctx, budget):
        adapter = ctx.adapter
        d = adapter.data
        if not self.seeded:
            self.seeded = True
            self.best = list(adapter.seed)
            self.current = list(self.best)
            if budget.remaining > 0.05:
                order = sorted(range(d.n), key=lambda i: (self.best[i], i))
                try:
                    polished = polish_aircraft(d, order, budget.child(budget.remaining * 0.65))
                except BudgetExpired:
                    polished = None
                if polished is not None and d.evaluate(polished) < d.evaluate(self.best):
                    self.best = polished
                    self.current = list(polished)
            yield SolutionProposal(paths=adapter.split(self.best))
            return
        if ctx.incumbent:
            incumbent = adapter.reconstruct(ctx.problem, ctx.incumbent)
            if d.evaluate(incumbent) < d.evaluate(self.best):
                self.best = list(incumbent)
                self.current = list(incumbent)
        work = budget.child(budget.remaining * 0.55)
        while not work.expired:
            self.iterations += 1
            order = sorted(range(d.n), key=lambda i: (self.current[i], i))
            a = ctx.rng.randrange(d.n)
            b = max(0, min(d.n - 1, a + ctx.rng.choice([-8, -4, -2, -1, 1, 2, 4, 8])))
            task = order.pop(a)
            order.insert(b, task)
            proposal = order_schedule(d, order)
            if proposal is None:
                continue
            cost = d.evaluate(proposal)
            best_cost = d.evaluate(self.best)
            if (cost < best_cost * 1.15 or self.iterations % 16 == 0) and work.remaining > 0.01:
                try:
                    polished = polish_aircraft(d, order, work.child(min(0.3, work.remaining * 0.8)))
                except BudgetExpired:
                    break
                if polished is not None:
                    proposal = polished
                    cost = d.evaluate(proposal)
            current_cost = d.evaluate(self.current)
            temperature = max(1, current_cost / d.n * 0.3)
            if cost < current_cost or ctx.rng.random() < math.exp(
                min(0, (current_cost - cost) / temperature)
            ):
                self.current = proposal
            if cost < best_cost:
                self.best = proposal
            if self.iterations % 100 == 0:
                self.current = list(self.best)
        yield SolutionProposal(paths=adapter.split(self.best))


class BatchGenerator:
    cooperative = True

    def __init__(self):
        self.seeded = False

    def generate(self, ctx, budget):
        adapter = ctx.adapter
        d = adapter.data
        if not self.seeded:
            self.seeded = True
            yield SolutionProposal(paths=adapter.split(adapter.seed))
            return
        incoming = [0] * d.n
        for successors in d.successors:
            for j in successors:
                incoming[j] += 1
        ready = [i for i, v in enumerate(incoming) if not v]
        sequence = []
        while ready:
            i = ready.pop(ctx.rng.randrange(len(ready)))
            sequence.append(i)
            for j in d.successors[i]:
                incoming[j] -= 1
                if not incoming[j]:
                    ready.append(j)
        if len(sequence) != d.n:
            return
        plan = [[] for _ in range(d.m)]
        for i in sequence:
            r = d.resource[i]
            if (
                plan[r]
                and ctx.rng.random() < 0.75
                and len(plan[r][-1]) < d.capacities[r]
                and (d.types[i], d.duration[i]) == (d.types[plan[r][-1][0]], d.duration[plan[r][-1][0]])
            ):
                plan[r][-1].append(i)
            else:
                plan[r].append([i])
        try:
            d.evaluate(plan)
        except ValueError:
            return
        yield SolutionProposal(paths=adapter.split(plan))


class JobCPGenerator:
    """Short full-model seed followed by resource-order LNS; no reference targets."""

    cooperative = True

    def __init__(self):
        self.round = 0

    def generate(self, ctx, budget):
        self.round += 1
        adapter = ctx.adapter
        d = adapter.data
        incumbent = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else adapter.seed
        work = budget.child(budget.remaining * 0.65)
        try:
            model, decode, _ = jobshop_model(d, work, incumbent)
            if self.round > 1:
                free = set(ctx.rng.sample(range(d.m), min(2, d.m)))
                by_name = {v.name: i for i, v in enumerate(model.proto.variables)}
                for m, order in enumerate(incumbent):
                    if m in free:
                        continue
                    for a, b in itertools.pairwise(order):
                        left = model.get_int_var_from_proto_index(by_name[f"s_{a}"])
                        right = model.get_int_var_from_proto_index(by_name[f"s_{b}"])
                        model.add(right >= left + d.durations[a])
            _, _status, solution = solve_model(model, decode, work, ctx.rng.randrange(2**30))
            if solution is not None:
                d.evaluate(solution)
                yield SolutionProposal(paths=adapter.split(solution))
        except BudgetExpired:
            return


class AircraftLNSGenerator:
    """Reorder a flight window while jointly retiming the whole feasible schedule."""

    cooperative = True

    def __init__(self):
        self.round = 0

    def generate(self, ctx, budget):
        self.round += 1
        adapter = ctx.adapter
        d = adapter.data
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else adapter.seed
        if warm is None:
            return
        work = budget.child(budget.remaining * 0.75)
        try:
            model, decode, _ = strengthened_aircraft(d, work, warm)
            order = sorted(range(d.n), key=lambda i: (warm[i], i))
            positions = {i: p for p, i in enumerate(order)}
            width = min(d.n, max(5, d.n // 5))
            start = ctx.rng.randrange(max(1, d.n - width + 1))
            free = set(order[start : start + width])
            if self.round % 3 == 0:
                costs = sorted(
                    range(d.n),
                    key=lambda i: (
                        d.early[i] * max(0, d.target[i] - warm[i]) + d.late[i] * max(0, warm[i] - d.target[i])
                    ),
                    reverse=True,
                )
                free.update(costs[: max(2, width // 3)])
            names = {v.name: i for i, v in enumerate(model.proto.variables)}
            for i in range(d.n):
                work.check()
                if i in free:
                    continue
                for j in range(i + 1, d.n):
                    name = f"before_{i}_{j}"
                    if j not in free and name in names:
                        model.add(
                            model.get_bool_var_from_proto_index(names[name])
                            == int(positions[i] < positions[j])
                        )
            _, _, solution = solve_model(model, decode, work, ctx.rng.randrange(2**30))
            if solution is not None:
                d.evaluate(solution)
                yield SolutionProposal(paths=adapter.split(solution))
        except BudgetExpired:
            return


class AdaptiveAircraftLNSGenerator:
    """Mix unrestricted seed/refresh solves with expanding order neighbourhoods.

    Retiming stays global. Only the order of flights outside the neighbourhood
    is fixed, so repairs can shift the rest of the schedule as necessary.
    """

    cooperative = True

    def __init__(self):
        self.round = 0
        self.stalled = 0
        self.best = float("inf")

    def generate(self, ctx, budget):
        self.round += 1
        adapter, d = ctx.adapter, ctx.adapter.data
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else adapter.seed
        if warm is None:
            return
        cost = d.evaluate(warm)
        self.stalled = 0 if cost < self.best else self.stalled + 1
        self.best = min(self.best, cost)
        work = budget.child(budget.remaining * 0.8)
        try:
            model, decode, _ = strengthened_aircraft(d, work, warm)
            variables = {v.name: i for i, v in enumerate(model.proto.variables)}
            # Restrict to non-worsening solutions without changing feasibility of
            # the incumbent. All integer objective coefficients remain exact.
            objective = sum(
                d.early[i] * model.get_int_var_from_proto_index(variables[f"early_{i}"])
                + d.late[i] * model.get_int_var_from_proto_index(variables[f"late_{i}"])
                for i in range(d.n)
            )
            model.add(objective <= round(cost * d.scale))
            if self.round != 1 and self.round % 5 != 0:
                order = sorted(range(d.n), key=lambda i: (warm[i], i))
                positions = {i: p for p, i in enumerate(order)}
                width = min(d.n, max(5, d.n * (2 + min(4, self.stalled)) // 10))
                start = ctx.rng.randrange(max(1, d.n - width + 1))
                free = set(order[start : start + width])
                if self.round % 2 == 0:
                    expensive = sorted(
                        range(d.n),
                        key=lambda i: (
                            d.early[i] * max(0, d.target[i] - warm[i])
                            + d.late[i] * max(0, warm[i] - d.target[i])
                        ),
                        reverse=True,
                    )
                    free.update(expensive[: max(2, width // 3)])
                for i in range(d.n):
                    work.check()
                    if i in free:
                        continue
                    for j in range(i + 1, d.n):
                        name = f"before_{i}_{j}"
                        if j not in free and name in variables:
                            model.add(
                                model.get_bool_var_from_proto_index(variables[name])
                                == int(positions[i] < positions[j])
                            )
            _, _, solution = solve_model(model, decode, work, ctx.rng.randrange(2**30))
            if solution is not None:
                d.evaluate(solution)
                yield SolutionProposal(paths=adapter.split(solution))
        except BudgetExpired:
            return


class AdaptiveJobLNSGenerator:
    """Alternate full-model refreshes and increasingly large machine repairs."""

    cooperative = True

    def __init__(self):
        self.round = 0
        self.stalled = 0
        self.best = float("inf")

    def generate(self, ctx, budget):
        self.round += 1
        adapter, d = ctx.adapter, ctx.adapter.data
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else adapter.seed
        cost = d.evaluate(warm)
        self.stalled = 0 if cost < self.best else self.stalled + 1
        self.best = min(self.best, cost)
        work = budget.child(budget.remaining * 0.8)
        try:
            model, decode, _ = jobshop_model(d, work, warm)
            variables = {v.name: i for i, v in enumerate(model.proto.variables)}
            model.add(model.get_int_var_from_proto_index(variables["makespan"]) <= cost)
            if self.round != 1 and self.round % 4 != 0:
                width = min(d.m, 2 + self.stalled // 2)
                free = set(ctx.rng.sample(range(d.m), width))
                for m, order in enumerate(warm):
                    if m in free:
                        continue
                    for a, b in itertools.pairwise(order):
                        model.add(
                            model.get_int_var_from_proto_index(variables[f"s_{b}"])
                            >= model.get_int_var_from_proto_index(variables[f"s_{a}"]) + d.durations[a]
                        )
            _, _, solution = solve_model(model, decode, work, ctx.rng.randrange(2**30))
            if solution is not None:
                d.evaluate(solution)
                yield SolutionProposal(paths=adapter.split(solution))
        except BudgetExpired:
            return


class BatchLNSGenerator:
    """Repair complete batch assignments while allowing global start-time shifts."""

    cooperative = True

    def __init__(self):
        self.round = 0

    def generate(self, ctx, budget):
        from .models import batch_full_model

        self.round += 1
        adapter, d = ctx.adapter, ctx.adapter.data
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else adapter.seed
        work = budget.child(budget.remaining * 0.8)
        try:
            model, decode, _ = batch_full_model(d, work, warm)
            variables = {v.name: i for i, v in enumerate(model.proto.variables)}
            model.add(model.get_int_var_from_proto_index(variables["makespan"]) <= d.evaluate(warm))
            if self.round != 1 and self.round % 4 != 0:
                free = set(ctx.rng.sample(range(d.m), min(d.m, 1 + self.round % 3)))
                for resource, groups in enumerate(warm):
                    if resource in free:
                        continue
                    for b, group in enumerate(groups):
                        for i in group:
                            model.add(model.get_bool_var_from_proto_index(variables[f"x_{i}_{b}"]) == 1)
            _, _, solution = solve_model(model, decode, work, ctx.rng.randrange(2**30))
            if solution is not None:
                d.evaluate(solution)
                yield SolutionProposal(paths=adapter.split(solution))
        except BudgetExpired:
            return
