"""Additional standalone competitors, independently scored on original objectives."""

from __future__ import annotations

import random

from ortools.linear_solver import pywraplp


def scip_model(d, budget, seed):
    m = pywraplp.Solver.CreateSolver("SCIP")
    if m is None:
        raise RuntimeError("SCIP unavailable")
    m.SetNumThreads(budget.workers)
    hint_vars = []
    hint_values = []
    if d.family == "advertising":
        # Exact algebraic binary-continuous product linearization; no fixed-point approximation.
        x = [[m.BoolVar(f"x_{s}_{a}") for a in range(d.m)] for s in range(d.n)]
        for row in x:
            m.Add(m.Sum(row) == 1)
        final = []
        for a in range(d.m):
            budget.check()
            previous = 1.0
            q_hint = 1.0
            for s in range(d.n):
                current = m.NumVar(0, 1, f"q_{s}_{a}")
                product = m.NumVar(0, 1, f"z_{s}_{a}")
                m.Add(product <= previous)
                m.Add(product <= x[s][a])
                m.Add(product >= previous + x[s][a] - 1)
                m.Add(current == previous - d.probability[s][a] * product)
                if seed is not None:
                    chosen = int(seed[s] == a)
                    product_hint = q_hint * chosen
                    q_hint -= d.probability[s][a] * product_hint
                    hint_vars.extend([x[s][a], product, current])
                    hint_values.extend([chosen, product_hint, q_hint])
                previous = current
            final.append(previous)
        m.Maximize(m.Sum(v * (1 - q) for v, q in zip(d.values, final)))

        def decode(solver):
            return [max(range(d.m), key=lambda a: x[s][a].solution_value()) for s in range(d.n)]

        scale = 1
    elif d.family == "aircraft":
        ts = [m.IntVar(d.earliest[i], d.latest[i], f"t_{i}") for i in range(d.n)]
        cost = []
        for i, t in enumerate(ts):
            budget.check()
            e = m.NumVar(0, d.target[i] - d.earliest[i], f"e_{i}")
            l = m.NumVar(0, d.latest[i] - d.target[i], f"l_{i}")
            m.Add(e >= d.target[i] - t)
            m.Add(l >= t - d.target[i])
            cost.append(d.early[i] * e + d.late[i] * l)
            if seed is not None:
                hint_vars.extend([t, e, l])
                hint_values.extend([seed[i], max(0, d.target[i] - seed[i]), max(0, seed[i] - d.target[i])])
        for i in range(d.n):
            budget.check()
            for j in range(i + 1, d.n):
                if (
                    d.latest[i] + d.separation[i][j] <= d.earliest[j]
                    or d.latest[j] + d.separation[j][i] <= d.earliest[i]
                ):
                    continue
                if d.earliest[i] + d.separation[i][j] > d.latest[j]:
                    m.Add(ts[i] >= ts[j] + d.separation[j][i])
                    continue
                if d.earliest[j] + d.separation[j][i] > d.latest[i]:
                    m.Add(ts[j] >= ts[i] + d.separation[i][j])
                    continue
                before = m.BoolVar(f"b_{i}_{j}")
                big_ij = max(0, d.latest[i] + d.separation[i][j] - d.earliest[j])
                big_ji = max(0, d.latest[j] + d.separation[j][i] - d.earliest[i])
                m.Add(ts[j] >= ts[i] + d.separation[i][j] - big_ij * (1 - before))
                m.Add(ts[i] >= ts[j] + d.separation[j][i] - big_ji * before)
                if seed is not None:
                    hint_vars.append(before)
                    hint_values.append(int((seed[i], i) < (seed[j], j)))
        m.Minimize(m.Sum(cost))
        scale = d.scale

        def decode(solver):
            return [round(t.solution_value()) for t in ts]
    else:
        horizon = sum(d.duration)
        ts = [m.IntVar(0, horizon - d.duration[i], f"t_{i}") for i in range(d.n)]
        assignments = {}
        for r in range(d.m):
            budget.check()
            tasks = [i for i in range(d.n) if d.resource[i] == r]
            k = len(tasks)
            maximum = max((d.duration[i] for i in tasks), default=0)
            lo = min((d.types[i] for i in tasks), default=0)
            hi = max((d.types[i] for i in tasks), default=0)
            bs = [m.IntVar(0, horizon, f"bs_{r}_{b}") for b in range(k)]
            be = [m.IntVar(0, horizon, f"be_{r}_{b}") for b in range(k)]
            active = [m.BoolVar(f"active_{r}_{b}") for b in range(k)]
            durations = [m.IntVar(0, maximum, f"dur_{r}_{b}") for b in range(k)]
            types = [m.IntVar(lo, hi, f"type_{r}_{b}") for b in range(k)]
            for b in range(k):
                m.Add(be[b] == bs[b] + durations[b])
                m.Add(durations[b] <= maximum * active[b])
                if b:
                    m.Add(bs[b] >= be[b - 1])
                    m.Add(active[b] <= active[b - 1])
            for i in tasks:
                xs = [m.BoolVar(f"x_{i}_{b}") for b in range(k)]
                assignments[i] = xs
                m.Add(m.Sum(xs) == 1)
                for b, x in enumerate(xs):
                    m.Add(ts[i] - bs[b] <= horizon * (1 - x))
                    m.Add(bs[b] - ts[i] <= horizon * (1 - x))
                    m.Add(durations[b] - d.duration[i] <= maximum * (1 - x))
                    m.Add(d.duration[i] - durations[b] <= maximum * (1 - x))
                    m.Add(types[b] - d.types[i] <= (hi - lo) * (1 - x))
                    m.Add(d.types[i] - types[b] <= (hi - lo) * (1 - x))
                    if seed is not None:
                        hint_vars.append(x)
                        hint_values.append(int(any(i in g for g in seed[r][b : b + 1])))
            for b in range(k):
                count = m.Sum(assignments[i][b] for i in tasks)
                m.Add(count <= d.capacities[r] * active[b])
                m.Add(count >= active[b])
        for i, js in enumerate(d.successors):
            for j in js:
                m.Add(ts[j] >= ts[i] + d.duration[i])
        cmax = m.IntVar(0, horizon, "makespan")
        for i in range(d.n):
            m.Add(cmax >= ts[i] + d.duration[i])
        m.Minimize(cmax)
        scale = 1

        def decode(solver):
            paths = []
            for r in range(d.m):
                tasks = [i for i in range(d.n) if d.resource[i] == r]
                groups = [
                    [i for i in tasks if assignments[i][b].solution_value() > 0.5] for b in range(len(tasks))
                ]
                paths.append([g for g in groups if g])
            return paths

    if hint_vars:
        m.SetHint(hint_vars, hint_values)
    return m, decode, scale


def local_search(d, budget, seed, trace, random_seed):
    rng = random.Random(random_seed)
    iteration = 0
    while not budget.expired:
        iteration += 1
        if d.family == "advertising":
            plan = list(trace.solution or seed)
            if iteration % 3 == 0:
                plan = [rng.randrange(d.m) for _ in range(d.n)]
            order = list(range(d.n))
            rng.shuffle(order)
            for _ in range(2):
                for s in order:
                    if budget.expired:
                        break
                    q = [1.0] * d.m
                    for j, a in enumerate(plan):
                        if j != s:
                            q[a] *= 1 - d.probability[j][a]
                    gains = [d.values[a] * q[a] * d.probability[s][a] for a in range(d.m)]
                    if iteration % 4 == 0 and rng.random() < 0.1:
                        candidates = sorted(range(d.m), key=lambda a: gains[a], reverse=True)[:5]
                        plan[s] = rng.choice(candidates)
                    else:
                        plan[s] = max(range(d.m), key=lambda a: gains[a])
                if budget.expired:
                    break
                rng.shuffle(order)
        elif d.family == "aircraft":
            base = trace.solution
            order = sorted(range(d.n), key=lambda i: ((base[i] if base else d.target[i]), i))
            a = rng.randrange(d.n)
            task = order.pop(a)
            order.insert(max(0, min(len(order), a + rng.randint(-5, 5))), task)
            plan = [0] * d.n
            previous = []
            for i in order:
                plan[i] = max(d.earliest[i], max((plan[j] + d.separation[j][i] for j in previous), default=0))
                previous.append(i)
            for i in reversed(order):
                later = order[order.index(i) + 1 :]
                upper = min(
                    d.latest[i], min((plan[j] - d.separation[i][j] for j in later), default=d.latest[i])
                )
                plan[i] = max(plan[i], min(d.target[i], upper))
        else:
            plan = []
            for r in range(d.m):
                tasks = [i for i in range(d.n) if d.resource[i] == r]
                rng.shuffle(tasks)
                groups = []
                for i in tasks:
                    if (
                        groups
                        and len(groups[-1]) < d.capacities[r]
                        and rng.random() < 0.8
                        and (d.types[i], d.duration[i]) == (d.types[groups[-1][0]], d.duration[groups[-1][0]])
                    ):
                        groups[-1].append(i)
                    else:
                        groups.append([i])
                plan.append(groups)
        if budget.expired:
            break
        try:
            trace.record(plan, "direct_local_search")
        except ValueError:
            pass
    return iteration
