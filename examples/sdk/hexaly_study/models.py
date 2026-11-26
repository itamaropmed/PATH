"""Original CP-SAT formulations. No Hexaly implementation code is copied."""

from __future__ import annotations

import time

from ortools.sat.python import cp_model


SURVIVAL_SCALE = 1_000_000


def greedy(data):
    if data.family == "advertising":
        survival = [1.0] * data.m
        choices = []
        for row in data.probability:
            a = max(range(data.m), key=lambda a: data.values[a] * survival[a] * row[a])
            choices.append(a)
            survival[a] *= 1 - row[a]
        return choices
    if data.family == "aircraft":
        candidates = []
        for key in (data.target, data.earliest, data.latest):
            order = sorted(range(data.n), key=lambda i: (key[i], i))
            for use_target in (True, False):
                times = [0] * data.n
                previous = []
                for i in order:
                    times[i] = max(
                        data.target[i] if use_target else data.earliest[i],
                        max((times[j] + data.separation[j][i] for j in previous), default=0),
                    )
                    previous.append(i)
                try:
                    candidates.append((data.evaluate(times), times))
                except ValueError:
                    pass
        return min(candidates, key=lambda x: x[0])[1] if candidates else None
    incoming = [0] * data.n
    for js in data.successors:
        for j in js:
            incoming[j] += 1
    ready = [i for i, x in enumerate(incoming) if not x]
    order = []
    while ready:
        i = ready.pop(0)
        order.append(i)
        for j in data.successors[i]:
            incoming[j] -= 1
            if incoming[j] == 0:
                ready.append(j)
    if len(order) != data.n:
        raise ValueError("cyclic batch input")
    return [[[i] for i in order if data.resource[i] == r] for r in range(data.m)]


def advertising_model(data, budget, seed):
    """Fixed-point survival recurrence: absolute true-profit error <= 1.5*n*max(v)/S."""
    model = cp_model.CpModel()
    n, m = data.n, data.m
    S = SURVIVAL_SCALE
    x = [[model.new_bool_var(f"x_{s}_{a}") for a in range(m)] for s in range(n)]
    for row in x:
        model.add_exactly_one(row)
    final = []
    for a in range(m):
        budget.check()
        previous = S
        survival_hint = S
        for s in range(n):
            q = round((1 - data.probability[s][a]) * S)
            current = model.new_int_var(0, S, f"survival_{s}_{a}")
            # Conditional floor(q*previous/S); constants stay safely within int64.
            model.add(S * current <= q * previous).only_enforce_if(x[s][a])
            model.add(q * previous <= S * current + S - 1).only_enforce_if(x[s][a])
            model.add(current == previous).only_enforce_if(x[s][a].Not())
            if seed is not None:
                chosen = seed[s] == a
                model.add_hint(x[s][a], int(chosen))
                if chosen:
                    survival_hint = q * survival_hint // S
                model.add_hint(current, survival_hint)
            previous = current
        final.append(previous)
    model.maximize(sum(data.values[a] * (S - final[a]) for a in range(m)))

    def decode(solver):
        return [next(a for a in range(m) if solver.value(x[s][a])) for s in range(n)]

    return model, decode, S


def aircraft_model(data, budget, seed, allowed=None):
    model = cp_model.CpModel()
    n = data.n
    times = []
    costs = []
    for i in range(n):
        budget.check()
        if allowed is None:
            t = model.new_int_var(data.earliest[i], data.latest[i], f"t_{i}")
        else:
            values = sorted(set(allowed[i]))
            if not values:
                return None, None, None
            t = model.new_int_var_from_domain(cp_model.Domain.from_values(values), f"t_{i}")
        times.append(t)
        early = model.new_int_var(0, data.target[i] - data.earliest[i], f"early_{i}")
        late = model.new_int_var(0, data.latest[i] - data.target[i], f"late_{i}")
        model.add_max_equality(early, [data.target[i] - t, 0])
        model.add_max_equality(late, [t - data.target[i], 0])
        costs.append(data.early[i] * early + data.late[i] * late)
        if seed is not None:
            model.add_hint(t, seed[i])
            model.add_hint(early, max(0, data.target[i] - seed[i]))
            model.add_hint(late, max(0, seed[i] - data.target[i]))
    lo = data.earliest if allowed is None else [min(row) for row in allowed]
    hi = data.latest if allowed is None else [max(row) for row in allowed]
    for i in range(n):
        budget.check()
        for j in range(i + 1, n):
            if hi[i] + data.separation[i][j] <= lo[j] or hi[j] + data.separation[j][i] <= lo[i]:
                continue
            if lo[i] + data.separation[i][j] > hi[j]:
                model.add(times[i] >= times[j] + data.separation[j][i])
                continue
            if lo[j] + data.separation[j][i] > hi[i]:
                model.add(times[j] >= times[i] + data.separation[i][j])
                continue
            before = model.new_bool_var(f"before_{i}_{j}")
            model.add(times[j] >= times[i] + data.separation[i][j]).only_enforce_if(before)
            model.add(times[i] >= times[j] + data.separation[j][i]).only_enforce_if(before.Not())
            if seed is not None:
                model.add_hint(before, int((seed[i], i) < (seed[j], j)))
    model.minimize(sum(costs))
    return model, lambda solver: [solver.value(t) for t in times], data.scale


def batch_full_model(data, budget, seed):
    model = cp_model.CpModel()
    horizon = sum(data.duration)
    starts = [model.new_int_var(0, horizon - data.duration[i], f"task_start_{i}") for i in range(data.n)]
    ends = [starts[i] + data.duration[i] for i in range(data.n)]
    assignments = {}
    for r in range(data.m):
        budget.check()
        tasks = [i for i in range(data.n) if data.resource[i] == r]
        k = len(tasks)
        bs = [model.new_int_var(0, horizon, f"bs_{r}_{b}") for b in range(k)]
        be = [model.new_int_var(0, horizon, f"be_{r}_{b}") for b in range(k)]
        active = [model.new_bool_var(f"active_{r}_{b}") for b in range(k)]
        duration = [
            model.new_int_var(0, max((data.duration[i] for i in tasks), default=0), f"dur_{r}_{b}")
            for b in range(k)
        ]
        types = [
            model.new_int_var(
                min((data.types[i] for i in tasks), default=0),
                max((data.types[i] for i in tasks), default=0),
                f"type_{r}_{b}",
            )
            for b in range(k)
        ]
        for b in range(k):
            model.add(be[b] == bs[b] + duration[b])
            model.add(duration[b] == 0).only_enforce_if(active[b].Not())
            if b:
                model.add(bs[b] >= be[b - 1])
                model.add(active[b] <= active[b - 1])
        for i in tasks:
            xs = [model.new_bool_var(f"x_{i}_{b}") for b in range(k)]
            assignments[i] = xs
            model.add_exactly_one(xs)
            for b, x in enumerate(xs):
                model.add(starts[i] == bs[b]).only_enforce_if(x)
                model.add(duration[b] == data.duration[i]).only_enforce_if(x)
                model.add(types[b] == data.types[i]).only_enforce_if(x)
                if seed is not None:
                    model.add_hint(x, int(any(i in group for group in seed[r][b : b + 1])))
        for b in range(k):
            count = sum(assignments[i][b] for i in tasks)
            model.add(count <= data.capacities[r] * active[b])
            model.add(count >= active[b])
    for i, js in enumerate(data.successors):
        for j in js:
            model.add(ends[i] <= starts[j])
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, ends)
    model.minimize(makespan)

    def decode(solver):
        paths = []
        for r in range(data.m):
            tasks = [i for i in range(data.n) if data.resource[i] == r]
            groups = [[i for i in tasks if solver.value(assignments[i][b])] for b in range(len(tasks))]
            paths.append([g for g in groups if g])
        return paths

    return model, decode, 1


def batch_bank_model(data, bank, budget):
    model = cp_model.CpModel()
    horizon = sum(data.duration)
    starts = [model.new_int_var(0, horizon - data.duration[i], f"s_{i}") for i in range(data.n)]
    choices = [model.new_bool_var(f"column_{i}") for i in range(len(bank))]
    for r in range(data.m):
        vs = [v for p, v in zip(bank, choices) if int(p.partition) == r]
        if not vs:
            return None, None, 1
        model.add_exactly_one(vs)
    for p, v in zip(bank, choices):
        budget.check()
        groups = p.payload["batches"]
        for g in groups:
            for i in g[1:]:
                model.add(starts[i] == starts[g[0]]).only_enforce_if(v)
        for a, b in zip(groups, groups[1:]):
            model.add(starts[b[0]] >= starts[a[0]] + data.duration[a[0]]).only_enforce_if(v)
    ends = [starts[i] + data.duration[i] for i in range(data.n)]
    for i, js in enumerate(data.successors):
        for j in js:
            model.add(ends[i] <= starts[j])
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, ends)
    model.minimize(makespan)
    return model, lambda solver: tuple(p for p, v in zip(bank, choices) if solver.value(v)), 1


class Trace:
    def __init__(self, data, started):
        self.data, self.started = data, started
        self.events = []
        self.solution = None
        self.best = None

    def record(self, solution, source):
        value = self.data.evaluate(solution)
        if self.best is None or (
            (value > self.best + 1e-8) if self.data.family == "advertising" else (value < self.best - 1e-8)
        ):
            self.best = value
            self.solution = solution
            self.events.append(
                {"seconds": time.monotonic() - self.started, "objective": value, "source": source}
            )


def solve_model(model, decode, budget, seed, trace=None):
    budget.check()
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = budget.remaining
    solver.parameters.num_search_workers = budget.workers
    solver.parameters.random_seed = seed

    class Callback(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            if trace is not None:
                trace.record(decode(self), "cpsat_incumbent")
            if budget.expired:
                self.stop_search()

    status = solver.solve(model, Callback())
    if status in (cp_model.FEASIBLE, cp_model.OPTIMAL):
        solution = decode(solver)
        if trace is not None:
            trace.record(solution, "cpsat_final")
        return solver, status, solution
    return solver, status, None
