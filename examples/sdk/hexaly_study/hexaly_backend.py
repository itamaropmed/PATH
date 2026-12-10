"""Original Hexaly models for the same independently validated public instances.

The optional proprietary solver is imported only when explicitly selected.
License contents are never read by this module or written to results.
"""

from __future__ import annotations

import math
import os
import tempfile
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path


def build_model(optimizer, data, budget):
    m = optimizer.model
    if data.family == "knapsack":
        x = [m.bool() for _ in data.model.weights]
        m.constraint(m.sum([w * v for w, v in zip(data.model.weights, x)]) <= data.model.capacity)
        objective = m.sum([p * v for p, v in zip(data.model.values, x)])
        m.maximize(objective)

        def decode():
            return [i for i, v in enumerate(x) if int(v.value)]

        def warm(selected):
            selected = set(selected)
            for i, v in enumerate(x):
                v.value = int(i in selected)

        return objective, decode, warm
    if data.family == "maxcut":
        sides = [m.bool() for _ in range(data.graph.vertices)]
        objective = m.sum([w * m.neq(sides[a], sides[b]) for a, b, w in data.graph.edges])
        m.constraint(sides[0] == 0)
        m.maximize(objective)

        def decode():
            return [int(s.value) for s in sides]

        def warm(solution):
            for variable, side in zip(sides, solution):
                variable.value = side

        return objective, decode, warm
    if data.family == "mode_schedule":
        from .mode_backend import build

        return build(optimizer, data, budget)
    if data.family == "packing":
        packing = data.packing
        assigned = [m.set(len(packing.sizes)) for _ in range(data.upper)]
        m.constraint(m.partition(assigned))
        for d, capacity in enumerate(packing.capacities):
            weights = m.array([row[d] for row in packing.sizes])
            load = m.lambda_function(lambda index: weights[index])
            for collection in assigned:
                budget.check()
                m.constraint(m.sum(collection, load) <= capacity)
        for a, b in packing.conflicts:
            for collection in assigned:
                m.constraint(m.or_(m.not_(m.contains(collection, a)), m.not_(m.contains(collection, b))))
        objective = m.sum([m.count(collection) > 0 for collection in assigned])
        m.constraint(objective >= packing.lower_bound())
        m.minimize(objective)

        def decode():
            return [sorted(int(item) for item in collection.value) for collection in assigned]

        def warm(solution):
            for collection, items in zip(assigned, packing.canonical(solution, data.upper)):
                collection.value.clear()
                for item in items:
                    collection.value.add(item)

    elif data.family == "advertising":
        assigned = [m.set(data.n) for _ in range(data.m)]
        m.constraint(m.partition(assigned))
        profits = []
        for a in range(data.m):
            budget.check()
            survival = m.array([1 - data.probability[s][a] for s in range(data.n)])
            factor = m.lambda_function(lambda index: survival[index])
            profits.append(data.values[a] * (1 - m.prod(assigned[a], factor)))
        objective = m.sum(profits)
        m.maximize(objective)

        def decode():
            result = [None] * data.n
            for a, collection in enumerate(assigned):
                for slot in collection.value:
                    result[int(slot)] = a
            return result

        def warm(solution):
            for collection in assigned:
                collection.value.clear()
            for slot, ad in enumerate(solution):
                assigned[ad].value.add(slot)

    elif data.family == "aircraft":
        times = [m.int(a, b) for a, b in zip(data.earliest, data.latest)]
        for i in range(data.n):
            budget.check()
            for j in range(i):
                m.constraint(
                    m.or_(
                        times[i] >= times[j] + data.separation[j][i],
                        times[j] >= times[i] + data.separation[i][j],
                    )
                )
        objective = (
            m.sum(
                [
                    data.early[i] * m.max(0, data.target[i] - times[i])
                    + data.late[i] * m.max(0, times[i] - data.target[i])
                    for i in range(data.n)
                ]
            )
            / data.scale
        )
        m.minimize(objective)

        def decode():
            return [int(v.value) for v in times]

        def warm(solution):
            for v, t in zip(times, solution):
                v.value = t

    elif data.family == "rcpsp":
        project = data.project
        tasks = project.activities
        intervals = [m.interval(0, project.horizon) for _ in tasks]
        starts = [m.start(interval) for interval in intervals]
        for interval, task in zip(intervals, tasks):
            budget.check()
            m.constraint(m.length(interval) == task.duration)
        ids = {task.id: i for i, task in enumerate(tasks)}
        for a, b in project.precedence:
            m.constraint(starts[ids[b]] >= m.end(intervals[ids[a]]))
        objective = m.max([m.end(interval) for interval in intervals])
        for resource, capacity in project.capacities.items():
            active = [i for i, task in enumerate(tasks) if task.duration and task.demands.get(resource, 0)]
            if active:
                respected = m.lambda_function(
                    lambda t: (
                        m.sum([tasks[i].demands[resource] * m.contains(intervals[i], t) for i in active])
                        <= capacity
                    )
                )
                m.constraint(m.and_(m.range(objective), respected))
        m.minimize(objective)

        def decode():
            return [int(start.value) for start in starts]

        def warm(solution):
            import hexaly.optimizer as hx

            for interval, start, task in zip(intervals, solution, tasks):
                interval.value = hx.HxInterval(start, start + task.duration)

    elif data.family == "jobshop":
        from .scheduling import earliest_starts

        horizon = sum(data.durations)
        intervals = [m.interval(0, horizon) for _ in data.durations]
        for interval, duration in zip(intervals, data.durations):
            m.constraint(m.length(interval) == duration)
        starts = [m.start(interval) for interval in intervals]
        orders = []
        groups = [[i for i in range(data.n) if data.resource[i] == resource] for resource in range(data.m)]
        for tasks in groups:
            budget.check()
            sequence = m.list(len(tasks))
            orders.append(sequence)
            m.constraint(m.count(sequence) == len(tasks))
            if len(tasks) > 1:
                first = m.array([starts[i] for i in tasks])
                last = m.array([starts[i] + data.durations[i] for i in tasks])
                edge = m.lambda_function(lambda k: last[sequence[k]] <= first[sequence[k + 1]])
                m.constraint(m.and_(m.range(0, len(tasks) - 1), edge))
        for a, b in data.precedence:
            m.constraint(starts[b] >= starts[a] + data.durations[a])
        objective = m.max([starts[i] + data.durations[i] for i in range(data.n)])
        m.minimize(objective)

        def decode():
            return [[tasks[int(v)] for v in order.value] for tasks, order in zip(groups, orders)]

        def warm(solution):
            times = earliest_starts(data, solution)
            import hexaly.optimizer as hx

            for v, t, duration in zip(intervals, times, data.durations):
                v.value = hx.HxInterval(t, t + duration)
            for tasks, order, values in zip(groups, orders, solution):
                order.value.clear()
                positions = {task: i for i, task in enumerate(tasks)}
                for task in values:
                    order.value.add(positions[task])
    else:
        # Ordered batch indices per fixed resource. Equal indices imply the same
        # simultaneous batch; distinct indices impose resource non-overlap.
        horizon = sum(data.duration)
        starts = [m.int(0, horizon - d) for d in data.duration]
        batches = [None] * data.n
        by_resource = [[i for i in range(data.n) if data.resource[i] == r] for r in range(data.m)]
        for r, tasks in enumerate(by_resource):
            budget.check()
            for i in tasks:
                batches[i] = m.int(0, len(tasks) - 1)
            for slot in range(len(tasks)):
                m.constraint(m.sum([m.iif(batches[i] == slot, 1, 0) for i in tasks]) <= data.capacities[r])
            for pos, i in enumerate(tasks):
                for j in tasks[:pos]:
                    compatible = (data.types[i], data.duration[i]) == (data.types[j], data.duration[j])
                    if compatible:
                        m.constraint(m.or_(batches[i] != batches[j], starts[i] == starts[j]))
                    else:
                        m.constraint(batches[i] != batches[j])
                    m.constraint(m.or_(batches[i] >= batches[j], starts[i] + data.duration[i] <= starts[j]))
                    m.constraint(m.or_(batches[j] >= batches[i], starts[j] + data.duration[j] <= starts[i]))
        for i, successors in enumerate(data.successors):
            for j in successors:
                m.constraint(starts[i] + data.duration[i] <= starts[j])
        objective = m.max([starts[i] + data.duration[i] for i in range(data.n)])
        m.minimize(objective)

        def decode():
            paths = []
            for tasks in by_resource:
                groups = defaultdict(list)
                for i in tasks:
                    groups[int(batches[i].value)].append(i)
                paths.append([groups[k] for k in sorted(groups)])
            return paths

        def warm(solution):
            # Reconstruct earliest starts independently from the ordered groups.
            groups = [g for path in solution for g in path]
            task_group = {i: g for g, members in enumerate(groups) for i in members}
            edges = set()
            for path in solution:
                for a, b in zip(path, path[1:]):
                    edges.add((task_group[a[0]], task_group[b[0]]))
            for i, successors in enumerate(data.successors):
                for j in successors:
                    edges.add((task_group[i], task_group[j]))
            start = [0] * len(groups)
            for _ in groups:
                for a, b in edges:
                    start[b] = max(start[b], start[a] + data.duration[groups[a][0]])
            for path in solution:
                for b, members in enumerate(path):
                    for i in members:
                        batches[i].value = b
                        starts[i].value = start[task_group[i]]

    return objective, decode, warm


def _solve_hexaly(data, budget, common, trace, seed, stop_policy=None):
    import hexaly.optimizer as hx

    with hx.HexalyOptimizer() as opt:
        objective, decode, warm = build_model(opt, data, budget)
        budget.check()
        opt.model.close()
        if common is not None:
            warm(common)
        opt.param.seed = seed
        opt.param.nb_threads = budget.workers
        opt.param.verbosity = 0
        # Default relative-gap stopping can label distinct integer scores OPTIMAL.
        opt.param.set_gap_limit(0.0)
        # Millisecond precision is not supported by this API's integer limit.
        # Use a frequent deadline tick; the external runner also records overrun.
        opt.param.time_limit = max(1, math.ceil(budget.remaining))
        opt.param.time_between_ticks = 1
        opt.param.iteration_between_ticks = 100
        observed = [0.0]

        def tick(optimizer, _):
            if budget.expired:
                optimizer.stop()
                return
            now = time.monotonic()
            if now - observed[0] >= 0.05 and optimizer.solution.status in (
                hx.HxSolutionStatus.FEASIBLE,
                hx.HxSolutionStatus.OPTIMAL,
            ):
                trace.record(decode(), "hexaly_observation")
                observed[0] = now
                if stop_policy is not None and stop_policy(trace, now):
                    optimizer.stop()
                if hasattr(trace, "bounds"):
                    bound = float(optimizer.solution.get_objective_bound(0))
                    if math.isfinite(bound):
                        trace.bounds.append(
                            {"seconds": now - trace.started, "bound": bound, "scope": "global"}
                        )

        opt.add_callback(hx.HxCallbackType.TIME_TICKED, tick)
        opt.add_callback(hx.HxCallbackType.ITERATION_TICKED, tick)
        opt.add_callback(hx.HxCallbackType.PHASE_ENDED, tick)
        budget.check()
        trace.model_ready_s = time.monotonic() - trace.started
        opt.solve()
        # Public API statistics are available after solve() stops, not from a running callback.
        trace.solver_statistics = {
            "iterations": int(opt.statistics.nb_iterations),
            "solver_running_time_s": int(opt.statistics.running_time),
            "model_ready_s": trace.model_ready_s,
            "scope": "Hexaly API iterations; not comparable to another solver's move count",
        }
        status = opt.solution.status
        if status in (hx.HxSolutionStatus.FEASIBLE, hx.HxSolutionStatus.OPTIMAL):
            solution = decode()
            actual = data.evaluate(solution)
            trace.record(solution, "hexaly_final")
            if status == hx.HxSolutionStatus.OPTIMAL and not math.isclose(
                actual, objective.value, abs_tol=1e-6, rel_tol=1e-9
            ):
                raise ValueError("Hexaly objective disagrees with independent validation")
        proof = "none"
        if status == hx.HxSolutionStatus.OPTIMAL:
            bound = float(opt.solution.get_objective_bound(0))
            # Preserve raw status but require a closed absolute gap for a proof claim.
            if math.isfinite(bound) and math.isclose(actual, bound, abs_tol=1e-6, rel_tol=0):
                proof = "global"
        return status.name, proof


@contextmanager
def license_token(budget):
    """Serialize this user's licensed jobs, without reading or copying license data."""
    name = "pathopt-hexaly-" + str(getattr(os, "getuid", lambda: "user")()) + ".lock"
    path = Path(tempfile.gettempdir()) / name
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    acquired = False
    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            os.lseek(fd, 0, 0)

            def lock():
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

            def unlock():
                os.lseek(fd, 0, 0)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def lock():
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def unlock():
                fcntl.flock(fd, fcntl.LOCK_UN)

        while not acquired:
            budget.check()
            try:
                lock()
                acquired = True
            except BlockingIOError, PermissionError:
                budget.cancelled.wait(min(0.01, budget.remaining))
        yield
    finally:
        if acquired:
            unlock()
        os.close(fd)


def solve_hexaly(data, budget, common, trace, seed):
    with license_token(budget):
        return _solve_hexaly(data, budget, common, trace, seed)
