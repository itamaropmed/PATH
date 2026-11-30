"""Independent interval/list Hexaly models for mode-aware scheduling comparisons."""

from __future__ import annotations


def permutation_order(data, points):
    positions = {t.id: i for i, t in enumerate(data.tasks)}
    groups = data.permutation_groups
    count = len(groups[0])
    before = [set() for _ in range(count)]
    degree = [0] * count

    def end(name):
        i = positions[name]
        mode, start = points[i]
        return start + data.tasks[i].modes[mode].duration

    for j in range(count):
        for k in range(j + 1, count):
            forward = all(end(g[j]) <= points[positions[g[k]]][1] for g in groups)
            backward = all(end(g[k]) <= points[positions[g[j]]][1] for g in groups)
            if not forward and not backward:
                raise ValueError("no common permutation")
            if not backward:
                before[j].add(k)
                degree[k] += 1
            elif not forward:
                before[k].add(j)
                degree[j] += 1
    ready = [i for i, n in enumerate(degree) if n == 0]
    order = []
    while ready:
        j = ready.pop(0)
        order.append(j)
        for k in sorted(before[j]):
            degree[k] -= 1
            if degree[k] == 0:
                ready.append(k)
    if len(order) != count:
        raise ValueError("inconsistent permutation cycle")
    return order


def build(optimizer, wrapper, budget):
    data = wrapper.model
    m = optimizer.model
    n = len(data.tasks)
    positions = {t.id: i for i, t in enumerate(data.tasks)}
    if wrapper.template_id == "parallel-machine-scheduling-problem-pms":
        from pathopt.schedule_templates import parallel_structure

        structure = parallel_structure(data)
        if structure is None:
            raise ValueError("parallel specialization cannot omit variant rules")
        resources, durations, options = structure
        bins = [m.set(n) for _ in resources]
        m.constraint(m.partition(bins))
        weights = m.array(durations)
        load = m.lambda_function(lambda i: weights[i])
        objective = m.max([m.sum(b, load) for b in bins])
        m.minimize(objective)

        def decode():
            points = [None] * n
            for r, b in enumerate(bins):
                end = 0
                for i in sorted(int(x) for x in b.value):
                    points[i] = (options[i][r], end)
                    end += durations[i]
            return points

        def warm(points):
            for b in bins:
                b.value.clear()
            for i, (mode, _) in enumerate(points):
                bins[next(r for r in range(len(resources)) if options[i][r] == mode)].value.add(i)

        return objective, decode, warm
    if wrapper.template_id == "flow-shop-problem":
        groups = data.permutation_groups
        if (
            not groups
            or data.budgets
            or any(t.release or t.latest_end is not None or len(t.modes) != 1 for t in data.tasks)
        ):
            raise ValueError("flow specialization cannot omit variant rules")
        count = len(groups[0])
        order = m.list(count)
        m.constraint(m.count(order) == count)
        durations = [
            m.array([data.tasks[positions[name]].modes[0].duration for name in group]) for group in groups
        ]
        previous = [0] * len(groups)
        for p in range(count):
            current = []
            for stage in range(len(groups)):
                budget.check()
                value = (
                    m.max(previous[stage], current[stage - 1] if stage else 0) + durations[stage][order[p]]
                )
                current.append(value)
            previous = current
        objective = previous[-1]
        m.minimize(objective)

        def decode():
            points = [None] * n
            last = [0] * len(groups)
            for j in (int(x) for x in order.value):
                row = []
                for stage, group in enumerate(groups):
                    i = positions[group[j]]
                    start = max(last[stage], row[-1] if row else 0)
                    points[i] = (0, start)
                    row.append(start + data.tasks[i].modes[0].duration)
                last = row
            return points

        def warm(points):
            order.value.clear()
            for j in permutation_order(data, points):
                order.value.add(j)

        return objective, decode, warm
    modes = [m.int(0, len(task.modes) - 1) for task in data.tasks]
    intervals = [m.interval(0, data.horizon) for _ in data.tasks]
    for i, task in enumerate(data.tasks):
        budget.check()
        duration = m.array([o.duration for o in task.modes])[modes[i]]
        m.constraint(m.length(intervals[i]) == duration)
        m.constraint(m.start(intervals[i]) >= task.release)
        if task.latest_end is not None:
            m.constraint(m.end(intervals[i]) <= task.latest_end)
    for a, b in data.precedence:
        m.constraint(m.end(intervals[positions[a]]) <= m.start(intervals[positions[b]]))
    objective = m.max([m.end(v) for v in intervals])
    m.minimize(objective)
    array = m.array(intervals)
    sequences = []
    for resource, capacity in data.capacities.items():
        budget.check()
        disjunctive = capacity == 1 and all(
            o.demands.get(resource, 0) in (0, 1) and (o.duration > 0 or not o.demands.get(resource, 0))
            for t in data.tasks
            for o in t.modes
        )
        weights = [
            m.array([o.demands.get(resource, 0) for o in t.modes])[modes[i]] for i, t in enumerate(data.tasks)
        ]
        if disjunctive:
            sequence = m.list(n)
            sequences.append((resource, sequence))
            for i in range(n):
                m.constraint(m.contains(sequence, i) == (weights[i] > 0))

            def ordered_edge(seq, values):
                return m.lambda_function(lambda k: m.end(values[seq[k]]) <= m.start(values[seq[k + 1]]))

            edge = ordered_edge(sequence, array)
            m.constraint(m.and_(m.range(0, m.max(0, m.count(sequence) - 1)), edge))
        else:

            def cumulative_rule(values, limit):
                return m.lambda_function(
                    lambda time: (
                        m.sum([values[i] * m.contains(intervals[i], time) for i in range(n)]) <= limit
                    )
                )

            respected = cumulative_rule(weights, capacity)
            m.constraint(m.and_(m.range(0, objective), respected))
    for resource, capacity in data.budgets.items():
        amounts = [
            m.array([o.consumption.get(resource, 0) for o in t.modes])[modes[i]]
            for i, t in enumerate(data.tasks)
        ]
        m.constraint(m.sum(amounts) <= capacity)
    permutation = None
    if data.permutation_groups:
        count = len(data.permutation_groups[0])
        permutation = m.list(count)
        m.constraint(m.count(permutation) == count)
        for group in data.permutation_groups:
            grouped = m.array([intervals[positions[name]] for name in group])

            def permutation_edge(values):
                return m.lambda_function(
                    lambda k: m.end(values[permutation[k]]) <= m.start(values[permutation[k + 1]])
                )

            edge = permutation_edge(grouped)
            m.constraint(m.and_(m.range(0, max(0, count - 1)), edge))
    # Build all read expressions before close(); decode must not create model expressions.
    start_expressions = [m.start(interval) for interval in intervals]

    def decode():
        return [(int(mode.value), int(start.value)) for mode, start in zip(modes, start_expressions)]

    def warm(points):
        import hexaly.optimizer as hx

        for i, (mode, start) in enumerate(points):
            modes[i].value = mode
            intervals[i].value = hx.HxInterval(start, start + data.tasks[i].modes[mode].duration)
        for resource, sequence in sequences:
            sequence.value.clear()
            active = [
                i
                for i, (mode, _) in enumerate(points)
                if data.tasks[i].modes[mode].demands.get(resource, 0) > 0
            ]
            active.sort(key=lambda i: (points[i][1], i))
            for i in active:
                sequence.value.add(i)
        if permutation is not None:
            permutation.value.clear()
            for j in permutation_order(data, points):
                permutation.value.add(j)

    return objective, decode, warm
