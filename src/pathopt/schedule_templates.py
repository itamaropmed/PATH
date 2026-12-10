"""Original model builders and strict public-data readers for scheduling templates."""

from __future__ import annotations

import re
from pathlib import Path

from .mode_schedule import ExecutionMode, ModeScheduleModel, ModeTask


def flexible_jobs(jobs, machines, *, id="flexible_jobs"):
    if type(machines) is not int or machines < 1:
        raise ValueError("positive machine count required")
    tasks = []
    edges = []
    blocks = {}
    for j, operations in enumerate(jobs):
        if not operations:
            raise ValueError("each job needs operations")
        block = []
        for k, options in enumerate(operations):
            name = f"j{j}:o{k}"
            block.append(name)
            if not options or any(
                type(m) is not int or not 0 <= m < machines or type(d) is not int or d < 0 for m, d in options
            ):
                raise ValueError("invalid machine/time alternatives")
            if len({m for m, _ in options}) != len(options):
                raise ValueError("duplicate machine alternative")
            tasks.append(
                ModeTask(
                    id=name, modes=tuple(ExecutionMode(duration=d, demands={f"m{m}": 1}) for m, d in options)
                )
            )
            if k:
                edges.append((block[k - 1], name))
        blocks[f"job{j}"] = tuple(block)
    return ModeScheduleModel(
        id=id,
        tasks=tuple(tasks),
        capacities={f"m{m}": 1 for m in range(machines)},
        precedence=tuple(edges),
        blocks=blocks,
    )


def parallel_machines(durations, machines, *, id="parallel_machines"):
    return flexible_jobs([[[(m, d) for m in range(machines)]] for d in durations], machines, id=id)


def flow_shop(times, *, id="permutation_flow_shop"):
    if not times or not times[0] or any(len(row) != len(times[0]) for row in times):
        raise ValueError("rectangular processing-time matrix required")
    machines = len(times[0])
    model = flexible_jobs([[[(m, d)] for m, d in enumerate(row)] for row in times], machines, id=id)
    groups = tuple(tuple(f"j{j}:o{m}" for j in range(len(times))) for m in range(machines))
    return ModeScheduleModel.model_validate({**model.model_dump(), "permutation_groups": groups})


def open_shop(jobs, machines, *, id="open_shop"):
    model = flexible_jobs(jobs, machines, id=id)
    data = model.model_dump()
    data["precedence"] = ()
    for j, (_, ids) in enumerate(model.blocks.items()):
        data["capacities"][f"job{j}"] = 1
        for task in data["tasks"]:
            if task["id"] in ids:
                for mode in task["modes"]:
                    mode["demands"][f"job{j}"] = 1
    return ModeScheduleModel.model_validate(data)


def read_fjsp(path):
    lines = [line.split() for line in Path(path).read_text().splitlines() if line.strip()]
    if not lines or len(lines[0]) not in (2, 3):
        raise ValueError("invalid FJSP header")
    n, m = map(int, lines[0][:2])
    if n < 1 or m < 1 or n > 10000 or m > 10000:
        raise ValueError("invalid FJSP dimensions")
    if len(lines[0]) == 3:
        float(lines[0][2])  # optional metadata: average number of alternatives
    values = [int(x) for row in lines[1:] for x in row]
    cursor = 0
    jobs = []

    def read():
        nonlocal cursor
        if cursor >= len(values):
            raise ValueError("truncated FJSP record")
        value = values[cursor]
        cursor += 1
        return value

    for _ in range(n):
        count = read()
        if not 1 <= count <= 10000:
            raise ValueError("invalid operation count")
        job = []
        for _ in range(count):
            count_modes = read()
            if not 1 <= count_modes <= m:
                raise ValueError("invalid alternative count")
            job.append([(read() - 1, read()) for _ in range(count_modes)])
        jobs.append(job)
    if cursor != len(values):
        raise ValueError("unexpected FJSP trailing values")
    return flexible_jobs(jobs, m, id=Path(path).stem)


def read_parallel(path):
    rows = [line.split() for line in Path(path).read_text().splitlines() if line.strip()]
    if not rows:
        raise ValueError("missing parallel-machine input")
    header = rows[0]
    if len(header) == 4 and header[:2] == ["p", "p_cmax"]:
        n, m = map(int, header[2:])
    elif len(header) == 2:
        n, m = map(int, header)
    else:
        raise ValueError("unsupported parallel-machine header")
    durations = [int(x) for row in rows[1:] for x in row]
    # The supplied OR-Library-style file terminates its n processing times with a single zero.
    if len(durations) == n + 1 and durations[-1] == 0:
        durations = durations[:-1]
    if n < 1 or m < 1 or len(durations) != n:
        raise ValueError("parallel-machine dimension mismatch")
    return parallel_machines(durations, m, id=Path(path).stem)


def read_flow_shop(path):
    rows = [line.split() for line in Path(path).read_text().splitlines() if line.strip()]
    if not rows or len(rows[0]) != 5:
        raise ValueError("expected Taillard flow-shop header")
    n, m, _, _, _ = map(int, rows[0])
    values = [int(v) for row in rows[1:] for v in row]
    if n < 1 or m < 1 or len(values) != n * m:
        raise ValueError("flow-shop dimensions do not match")
    # Taillard's processing-time matrix is machine-major.
    return flow_shop([[values[r * n + j] for r in range(m)] for j in range(n)], id=Path(path).stem)


def _taillard_shop(path):
    lines = [line.strip() for line in Path(path).read_text().splitlines() if line.strip()]
    if len(lines) < 4 or lines[0] != "nb_jobs nb_machines" or lines[2] != "Times":
        raise ValueError("unsupported Taillard shop header")
    header = list(map(int, lines[1].split()))
    if len(header) != 6:
        raise ValueError("invalid shop dimensions")
    n, m = header[:2]
    # Some supplied files append one reference objective after the matrices; it is not a constraint or a proof.
    if len(lines) == 5 + 2 * n:
        reference = lines.pop()
        if not reference.isdecimal():
            raise ValueError("invalid shop reference field")
    if n < 1 or m < 1 or len(lines) != 4 + 2 * n or lines[3 + n] != "Machines":
        raise ValueError("invalid shop matrix layout")
    times = [list(map(int, row.split())) for row in lines[3 : 3 + n]]
    machines = [list(map(int, row.split())) for row in lines[4 + n :]]
    if any(len(row) != m for row in times + machines) or any(
        set(row) != set(range(1, m + 1)) for row in machines
    ):
        raise ValueError("invalid shop machine permutation")
    jobs = [[[(machine - 1, d)] for machine, d in zip(row, ts)] for row, ts in zip(machines, times)]
    return jobs, m


def read_open_shop(path):
    jobs, machines = _taillard_shop(path)
    return open_shop(jobs, machines, id=Path(path).stem)


def read_job_shop(path):
    jobs, machines = _taillard_shop(path)
    return flexible_jobs(jobs, machines, id=Path(path).stem)


def read_patterson(path):
    values = [int(v) for v in Path(path).read_text().split()]
    cursor = 0

    def read():
        nonlocal cursor
        if cursor >= len(values):
            raise ValueError("truncated Patterson instance")
        value = values[cursor]
        cursor += 1
        return value

    n, m = read(), read()
    if not 1 <= n <= 10000 or not 0 <= m <= 1000:
        raise ValueError("invalid Patterson dimensions")
    capacities = {f"R{r}": read() for r in range(m)}
    tasks, edges = [], []
    for i in range(n):
        duration = read()
        demands = {f"R{r}": read() for r in range(m)}
        count = read()
        if not 0 <= count <= n:
            raise ValueError("invalid Patterson successor count")
        for _ in range(count):
            successor = read() - 1
            if not 0 <= successor < n:
                raise ValueError("invalid Patterson successor")
            edges.append((str(i), str(successor)))
        tasks.append(ModeTask(id=str(i), modes=(ExecutionMode(duration=duration, demands=demands),)))
    if cursor != len(values):
        raise ValueError("unexpected Patterson trailing values")
    return ModeScheduleModel(
        id=Path(path).stem, tasks=tuple(tasks), capacities=capacities, precedence=tuple(edges)
    )


def read_psplib_mm(path):
    text = Path(path).read_text()

    def number(pattern):
        values = re.findall(pattern, text, re.MULTILINE | re.IGNORECASE)
        if len(values) != 1:
            raise ValueError("missing or duplicate PSPLIB header field")
        return int(values[0])

    projects = number(r"^projects\s*:\s*(\d+)")
    if projects != 1:
        raise ValueError("multi-project MM files require a separate adapter")
    n = number(r"^jobs \(incl\. supersource/sink \):\s*(\d+)")
    horizon = number(r"^horizon\s*:\s*(\d+)")
    nr = number(r"^\s*- renewable\s*:\s*(\d+)")
    nn = number(r"^\s*- nonrenewable\s*:\s*(\d+)")
    nd = number(r"^\s*- doubly constrained\s*:\s*(\d+)")
    resource_ids = [f"R{i}" for i in range(nr)] + [f"N{i}" for i in range(nn)] + [f"D{i}" for i in range(nd)]

    def section(start, end=None):
        if text.count(start) != 1 or end is not None and text.count(end) != 1:
            raise ValueError("missing or repeated MM section")
        body = text.split(start, 1)[1]
        if end:
            body = body.split(end, 1)[0]
        return [[int(v) for v in line.split()] for line in body.splitlines() if re.match(r"^\s*\d", line)]

    rows = section("PRECEDENCE RELATIONS:", "REQUESTS/DURATIONS:")
    if len(rows) != n or sorted(row[0] for row in rows) != list(range(1, n + 1)):
        raise ValueError("MM job coverage mismatch")
    edges = []
    counts = {}
    for job, count, successors, *targets in rows:
        if count < 1 or successors != len(targets):
            raise ValueError("invalid MM precedence row")
        counts[job] = count
        edges.extend((str(job), str(t)) for t in targets)
    total_resources = nr + nn + nd
    modes = {i: [] for i in range(1, n + 1)}
    current = None
    for row in section("REQUESTS/DURATIONS:", "RESOURCEAVAILABILITIES:"):
        if len(row) == 3 + total_resources:
            current, mode, duration, *demands = row
        elif len(row) == 2 + total_resources and current is not None:
            mode, duration, *demands = row
        else:
            raise ValueError("invalid MM mode record")
        if current not in modes or mode != len(modes[current]) + 1:
            raise ValueError("invalid MM mode sequence")
        levels = dict(zip(resource_ids, demands))
        modes[current].append(
            ExecutionMode(
                duration=duration,
                demands={r: v for r, v in levels.items() if r.startswith(("R", "D"))},
                consumption={r: v for r, v in levels.items() if r.startswith(("N", "D"))},
            )
        )
    caps = [v for row in section("RESOURCEAVAILABILITIES:") for v in row]
    if len(caps) != total_resources or any(len(modes[i]) != counts[i] for i in modes):
        raise ValueError("MM resource or mode count mismatch")
    levels = dict(zip(resource_ids, caps))
    project_rows = section("PROJECT INFORMATION:", "PRECEDENCE RELATIONS:")
    if len(project_rows) != 1 or len(project_rows[0]) != 6:
        raise ValueError("unsupported MM project metadata")
    release = project_rows[0][2]
    return ModeScheduleModel(
        id=Path(path).stem,
        tasks=tuple(ModeTask(id=str(i), modes=tuple(modes[i]), release=release) for i in range(1, n + 1)),
        capacities={r: v for r, v in levels.items() if r.startswith(("R", "D"))},
        budgets={r: v for r, v in levels.items() if r.startswith(("N", "D"))},
        precedence=tuple(edges),
        horizon_limit=horizon,
    )


READERS = {
    "job-shop-scheduling-problem-jssp": read_job_shop,
    "resource-constrained-project-scheduling-problem-rcpsp": read_patterson,
    "flexible-job-shop-problem-fjsp": read_fjsp,
    "parallel-machine-scheduling-problem-pms": read_parallel,
    "flow-shop-problem": read_flow_shop,
    "open-shop-scheduling-problem-ossp": read_open_shop,
    "multi-mode-resource-constrained-project-scheduling-mrcpsp": read_psplib_mm,
}


def parallel_structure(data):
    """Recognize P||Cmax only when every rule matches; never drop variant features."""
    if (
        data.precedence
        or data.permutation_groups
        or data.budgets
        or not data.capacities
        or any(v != 1 for v in data.capacities.values())
    ):
        return None
    resources = tuple(data.capacities)
    durations = []
    options = []
    for task in data.tasks:
        if task.release or task.latest_end is not None or len(task.modes) != len(resources):
            return None
        if len({m.duration for m in task.modes}) != 1:
            return None
        by_resource = {}
        for k, m in enumerate(task.modes):
            if m.consumption or len(m.demands) != 1:
                return None
            r, amount = next(iter(m.demands.items()))
            if amount != 1 or r not in resources or r in by_resource:
                return None
            by_resource[r] = k
        if set(by_resource) != set(resources):
            return None
        durations.append(task.modes[0].duration)
        options.append([by_resource[r] for r in resources])
    return resources, durations, options


def parallel_cp_model(data, budget, warm=None):
    from ortools.sat.python import cp_model

    structure = parallel_structure(data)
    if structure is None:
        raise ValueError("model is not identical parallel-machine scheduling")
    resources, durations, options = structure
    model = cp_model.CpModel()
    rows = []
    for i in range(len(durations)):
        budget.check()
        row = [model.new_bool_var(f"assign_{i}_{r}") for r in range(len(resources))]
        model.add_exactly_one(row)
        rows.append(row)
    loads = [sum(durations[i] * rows[i][r] for i in range(len(rows))) for r in range(len(resources))]
    objective = model.new_int_var(0, data.horizon, "makespan")
    model.add_max_equality(objective, loads)
    model.add(objective >= (sum(durations) + len(resources) - 1) // len(resources))
    model.add(objective >= max(durations, default=0))
    model.minimize(objective)
    if warm is not None:
        data.evaluate(warm)
        for i, (mode, _) in enumerate(warm):
            for r, v in enumerate(rows[i]):
                model.add_hint(v, int(options[i][r] == mode))
        model.add_hint(objective, data.evaluate(warm))

    def decode(solver):
        ends = [0] * len(resources)
        points = []
        for i, row in enumerate(rows):
            r = next(r for r, v in enumerate(row) if solver.value(v))
            points.append((options[i][r], ends[r]))
            ends[r] += durations[i]
        return points

    return model, objective, decode


def load_schedule(template_id, path):
    """Load a supported explicit public format; never guess constraints from a filename."""
    from .errors import ConfigurationError

    try:
        reader = READERS[template_id]
    except KeyError as exc:
        raise ConfigurationError("unsupported scheduling template: " + str(template_id)) from exc
    return reader(path)
