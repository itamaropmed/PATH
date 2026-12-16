"""Hypergraph master for one window: choose one block (that person's assignments to the window's free shifts) per
person from the candidate schedules, so that no sub-shift exceeds its headcount, minimizing the production
objective lexicographically.

Hyperedges are the free sub-shifts: a block crosses every sub-shift it assigns its person to, and the chosen blocks
crossing one sub-shift may not outnumber its headcount. Coverage terms are recomputed from the chosen blocks; every
per-person term is taken from the candidate run that produced the block, since it depends on that person's
assignments only.
"""

import re
import time
from collections import defaultdict

from ortools.sat.python import cp_model

from validate import sub_shifts

STAFF_ID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
COVERAGE = [f'total_uncovered_shifts_priority_{p}' for p in (1, 2, 3)] + [
    f'total_missing_shifts_priority_{p}' for p in (1, 2, 3)
]
WEEKLY = 'max_hours_per_week:weekly_violation'


def blocks_of(schedule: dict, free: set[str]) -> dict[str, frozenset[str]]:
    by_staff: dict[str, set[str]] = defaultdict(set)
    for slots in schedule['assignments_by_day'].values():
        for staff_id, slot_ids in slots.items():
            by_staff[staff_id] |= {s for s in slot_ids if s.rpartition('__')[0] in free}
    return {k: frozenset(v) for k, v in by_staff.items()}


def person_terms(objective: dict, names: list[str]) -> dict[str, list[tuple[int, float]]]:
    """(position in the lexicographic order, value) of every per-person term, grouped by person."""
    terms: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for position, name in enumerate(names):
        match = STAFF_ID.search(name)
        if match and name in objective:
            terms[match.group()].append((position, float(objective[name] or 0)))
    return terms


def solve(window: dict, free: set[str], candidates: list[dict], names: list[str], seconds_per_level: float = 10.0,
          log=print) -> dict:
    """`candidates`: [{'name', 'schedule' (window slot ids), 'objective'}], the incumbent first."""
    started = time.monotonic()
    shifts = {s['id']: s for s in window['shifts'] if s['id'] in free}
    headcount = {f'{sid}__{i}': n for sid, s in shifts.items() for i, (_, n) in enumerate(sub_shifts(s))}
    staff = sorted({p for c in candidates for p in blocks_of(c['schedule'], free)} | {s['id'] for s in window['staff']})

    options: dict[str, list[tuple[frozenset, dict[int, float], str]]] = defaultdict(list)
    for cand in candidates:
        blocks = blocks_of(cand['schedule'], free)
        terms = person_terms(cand['objective'], names)
        for person in staff:
            block = blocks.get(person, frozenset())
            values = dict(terms.get(person, []))
            if any(block == b and values == v for b, v, _ in options[person]):
                continue
            options[person].append((block, values, cand['name']))

    model = cp_model.CpModel()
    choose = {p: [model.new_bool_var(f'x_{p}_{k}') for k in range(len(options[p]))] for p in staff}
    for p in staff:
        model.add_exactly_one(choose[p])
        model.add_hint(choose[p][0], 1)
        for var in choose[p][1:]:
            model.add_hint(var, 0)
    load: dict[str, list] = defaultdict(list)
    for p in staff:
        for k, (block, _, _) in enumerate(options[p]):
            for slot in block:
                load[slot].append(choose[p][k])
    for slot, cap in headcount.items():
        if load[slot]:
            model.add(sum(load[slot]) <= cap)

    missing = {slot: cap - sum(load[slot]) for slot, cap in headcount.items()}
    uncovered, missing_by_priority = defaultdict(list), defaultdict(list)
    for sid, shift in shifts.items():
        slots = [f'{sid}__{i}' for i in range(len(sub_shifts(shift)))]
        full = model.new_bool_var(f'full_{sid}')
        for slot in slots:
            model.add(sum(load[slot]) >= headcount[slot]).only_enforce_if(full)
        uncovered[shift['priority']].append(1 - full)
        missing_by_priority[shift['priority']] += [missing[s] for s in slots]

    levels = [sum(uncovered[p]) for p in (1, 2, 3)] + [sum(missing_by_priority[p]) for p in (1, 2, 3)]
    weekly_position = names.index(WEEKLY) if WEEKLY in names else None
    weekly_terms = []
    for p in staff:
        for k, (_, values, _) in enumerate(options[p]):
            v = sum(val for pos, val in values.items() if 'max_hours_per_week:weekly_' in names[pos])
            if v:
                weekly_terms.append(int(round(2 * v)) * choose[p][k])
    if weekly_position is not None:
        levels.append(sum(weekly_terms))

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 8
    solver.parameters.max_time_in_seconds = seconds_per_level
    fixed = []
    current = {p: 0 for p in staff}

    def minimize(expr) -> int | None:
        model.minimize(expr)
        status = solver.solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            log(f'master: level not solved ({solver.status_name(status)})')
            return None
        value = int(round(solver.objective_value))
        model.add(expr <= value)
        model.clear_hints()
        for p in staff:
            current[p] = next(k for k, var in enumerate(choose[p]) if solver.boolean_value(var))
            for k, var in enumerate(choose[p]):
                model.add_hint(var, int(k == current[p]))
        return value

    for expr in levels:
        fixed.append(minimize(expr))

    order = sorted({pos for p in staff for _, values, _ in options[p] for pos in values})
    by_position: dict[int, list[tuple[str, int, float]]] = defaultdict(list)
    for p in staff:
        for k, (_, values, _) in enumerate(options[p]):
            for pos, val in values.items():
                by_position[pos].append((p, k, val))
    solved_terms = 0
    for pos in order:
        entries = by_position[pos]
        person = entries[0][0]
        values = {k: val for _, k, val in entries}
        full_values = [values.get(k, 0.0) for k in range(len(options[person]))]
        if len(set(full_values)) == 1:
            continue
        expr = sum(int(round(4 * v)) * choose[person][k] for k, v in enumerate(full_values))
        if minimize(expr) is not None:
            solved_terms += 1

    chosen = {p: options[p][current[p]] for p in staff}
    sources = defaultdict(int)
    for block, _, name in chosen.values():
        sources[name] += 1
    days: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    day_of = {sid: s['start_time'][:10] for sid, s in shifts.items()}
    for p, (block, _, _) in chosen.items():
        for slot in sorted(block):
            days[day_of[slot.rpartition('__')[0]]][p].append(slot)
    log(f'master: coverage levels {fixed}, per-person terms solved {solved_terms}, blocks from {dict(sources)}, '
        f'{time.monotonic() - started:.0f}s')
    return {
        'schedule': {'assignments_by_day': {d: dict(v) for d, v in days.items()}},
        'levels': fixed,
        'sources': dict(sources),
        'options_per_person': sum(len(v) for v in options.values()) / max(1, len(options)),
    }
