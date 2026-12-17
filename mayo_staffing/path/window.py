"""Window sub-problems of a Gen2 staffing input, with the weeks around the window frozen to an incumbent schedule.

A window is a range of interior pay weeks. The input it produces holds the interior shifts unchanged, plus context
weeks on each side whose shifts keep only the positions the incumbent filled and pin those people. Interior shifts
that share a REQUIRED linked group or a shift-group dependency with a shift outside the interior are frozen the same
way, so every cross-boundary REQUIRED link sees the incumbent's assignments.
"""

import copy
from collections import defaultdict
from datetime import date, datetime, timedelta

from validate import sub_shifts


def week_of(shift: dict, start: date) -> int:
    return (datetime.fromisoformat(shift['start_time']).date() - start).days // 7


def plan_start(raw: dict) -> date:
    return date.fromisoformat(raw['metadata']['start_date'])


def n_weeks(raw: dict) -> int:
    start = plan_start(raw)
    return max(week_of(s, start) for s in raw['shifts']) + 1


def owners_by_slot(schedule: dict) -> dict[str, list[str]]:
    owners: dict[str, list[str]] = defaultdict(list)
    for by_staff in schedule['assignments_by_day'].values():
        for staff_id, slot_ids in by_staff.items():
            for slot_id in slot_ids:
                owners[slot_id].append(staff_id)
    return owners


def frozen_interior(raw: dict, interior: set[str]) -> set[str]:
    """Interior shifts tied by a REQUIRED link to a shift outside the interior, closed transitively.

    Shift-group dependencies are left out: in this input they are per pay week, apart from one horizon-wide REQUIRED
    dependency (12 h weekend on-call needs a weekend shift), which the window keeps trimmed to its horizon."""
    groups = [set(g['shift_ids']) for g in raw['rules'].get('linked_shift_groups', []) if g['level'] == 'required']
    frozen: set[str] = set()
    changed = True
    while changed:
        changed = False
        for members in groups:
            touches_outside = any(m not in interior or m in frozen for m in members)
            inside = (members & interior) - frozen
            if touches_outside and inside:
                frozen |= inside
                changed = True
    return frozen


def freeze_shift(shift: dict, owners: dict[str, list[str]], renumber: dict[str, str]) -> dict | None:
    """The shift reduced to the positions the incumbent filled, with those people pinned; None when nobody worked it.
    Sub-shift indices of the reduced shift are recorded in `renumber` (incumbent slot id -> window slot id)."""
    positions, pinned = [], []
    kept = 0
    for index, (position, _headcount) in enumerate(sub_shifts(shift)):
        assigned = owners.get(f'{shift["id"]}__{index}', [])
        if not assigned:
            continue
        renumber[f'{shift["id"]}__{index}'] = f'{shift["id"]}__{kept}'
        kept += 1
        positions += [copy.deepcopy(position) for _ in assigned]
        pinned += assigned
    if not positions:
        return None
    frozen = copy.deepcopy(shift)
    frozen['staff_demand'] = positions
    frozen['mandatory_staff'] = sorted(set(pinned))
    frozen['preferred_staff'] = []
    return frozen


def targets_needed_from_outside(raw: dict, incumbent: dict, in_horizon: list[dict], interior: set[str],
                                unstable: set[str]) -> set[str]:
    """Interior target shifts of a dependency that someone works only because of a source they work outside the
    window's horizon: the window sees no such source, so it would be free to drop the target. Targets in `unstable`
    shifts (being changed by another window at the same time) don't count as kept."""
    horizon_ids = {s['id'] for s in in_horizon}
    worked: dict[str, set[str]] = defaultdict(set)
    for slot_id, people in owners_by_slot(incumbent).items():
        for person in people:
            worked[person].add(slot_id.rpartition('__')[0])
    needed: set[str] = set()
    for dep in raw['rules'].get('shift_group_dependencies', []):
        sources = set(dep.get('source_shift_ids') or [])
        targets = set(dep.get('target_shift_ids') or [])
        if dep.get('level') != 'required' or not (targets & interior):
            continue
        for shifts in worked.values():
            if shifts & (sources - horizon_ids) and not shifts & (targets - horizon_ids - unstable):
                needed |= shifts & targets & interior
    return needed


def build_window(raw: dict, incumbent: dict, first: int, last: int, context: int,
                 unstable: set[str] = frozenset()) -> tuple[dict, set[str], dict]:
    """Gen2 input for interior weeks [first, last) with `context` frozen weeks on each side; returns it, the ids of
    the interior shifts the window may change, and the incumbent's assignments in the window's slot ids."""
    start = plan_start(raw)
    total = n_weeks(raw)
    lo, hi = max(0, first - context), min(total, last + context)
    owners = owners_by_slot(incumbent)
    in_horizon = [s for s in raw['shifts'] if lo <= week_of(s, start) < hi]
    interior = {s['id'] for s in in_horizon if first <= week_of(s, start) < last}
    frozen = frozen_interior(raw, interior) | targets_needed_from_outside(raw, incumbent, in_horizon, interior, unstable)
    free = interior - frozen
    shifts = []
    renumber: dict[str, str] = {}
    for shift in in_horizon:
        if shift['id'] in free:
            shifts.append(copy.deepcopy(shift))
            continue
        kept = freeze_shift(shift, owners, renumber)
        if kept is not None:
            shifts.append(kept)
    kept_ids = {s['id'] for s in shifts}
    rules = copy.deepcopy(raw['rules'])
    groups = []
    for group in rules.get('linked_shift_groups', []):
        members = [m for m in group['shift_ids'] if m in kept_ids]
        if len(members) >= 2 and (set(members) & free or group['level'] == 'forbidden'):
            groups.append({**group, 'shift_ids': members})
    rules['linked_shift_groups'] = groups
    deps = []
    horizon_shift_ids = {s['id'] for s in in_horizon}
    owner_shifts: dict[str, set[str]] = defaultdict(set)
    for slot_id, people in owners.items():
        for person in people:
            owner_shifts[person].add(slot_id.rpartition('__')[0])
    for dep in rules.get('shift_group_dependencies', []):
        trimmed = {k: ([m for m in v if m in kept_ids] if k.endswith('shift_ids') and isinstance(v, list) else v)
                   for k, v in dep.items()}
        outside_targets = set(dep.get('target_shift_ids') or []) - horizon_shift_ids - unstable
        if outside_targets and dep.get('applies_to') is None:
            satisfied_outside = {p for p, worked in owner_shifts.items() if worked & outside_targets}
            trimmed['applies_to'] = {'staff_ids': sorted({m['id'] for m in raw['staff']} - satisfied_outside)}
        sets = [v for k, v in trimmed.items() if k.endswith('shift_ids') and isinstance(v, list)]
        if sets and all(sets):
            deps.append(trimmed)
    rules['shift_group_dependencies'] = deps
    window = {
        **{k: copy.deepcopy(v) for k, v in raw.items() if k not in ('shifts', 'rules', 'metadata')},
        'metadata': {**raw['metadata'], 'start_date': str(start + timedelta(weeks=lo)),
                     'end_date': str(start + timedelta(weeks=hi) - timedelta(days=1)),
                     'plan_name': f'{raw["metadata"].get("plan_name", "")} window {first}-{last}'},
        'shifts': shifts,
        'rules': rules,
    }
    horizon_ids = {s['id'] for s in in_horizon}
    local: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for day, by_staff in incumbent['assignments_by_day'].items():
        for staff_id, slot_ids in by_staff.items():
            for slot_id in slot_ids:
                shift_id = slot_id.rpartition('__')[0]
                if shift_id in free:
                    local[day][staff_id].append(slot_id)
                elif shift_id in horizon_ids and slot_id in renumber:
                    local[day][staff_id].append(renumber[slot_id])
    incumbent_local = {'assignments_by_day': {d: dict(v) for d, v in local.items()}}
    return window, free, incumbent_local


def merge(incumbent: dict, window_schedule: dict, free: set[str]) -> dict:
    """The incumbent with every assignment to a free interior shift replaced by the window schedule's."""
    def keep(slot_id: str, from_window: bool) -> bool:
        return (slot_id.rpartition('__')[0] in free) == from_window

    days: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for source, from_window in ((incumbent, False), (window_schedule, True)):
        for day, by_staff in source['assignments_by_day'].items():
            for staff_id, slot_ids in by_staff.items():
                days[day][staff_id] += [s for s in slot_ids if keep(s, from_window)]
    return {'assignments_by_day': {d: {s: v for s, v in by.items() if v} for d, by in sorted(days.items())}}


def pin_staff(window: dict, incumbent_local: dict, free: set[str], movable: set[str]) -> dict:
    """The window with everyone outside `movable` pinned to their incumbent assignments in the free shifts: each
    such assignment becomes a mandatory pin, and their availability inside the free shifts' time span shrinks to
    the shifts they already work there."""
    pinned_window = copy.deepcopy(window)
    free_shifts = [s for s in pinned_window['shifts'] if s['id'] in free]
    if not free_shifts:
        return pinned_window
    span_start = min(datetime.fromisoformat(s['start_time']) for s in free_shifts)
    span_end = max(datetime.fromisoformat(s['end_time']) for s in free_shifts)
    by_id = {s['id']: s for s in free_shifts}
    worked: dict[str, set[str]] = defaultdict(set)
    for slots in incumbent_local['assignments_by_day'].values():
        for staff_id, slot_ids in slots.items():
            for slot_id in slot_ids:
                shift_id = slot_id.rpartition('__')[0]
                if shift_id in by_id:
                    worked[staff_id].add(shift_id)
    all_by_id = {s['id']: s for s in pinned_window['shifts']}
    edge_work: dict[str, set[str]] = defaultdict(set)
    for slots in incumbent_local['assignments_by_day'].values():
        for staff_id, slot_ids in slots.items():
            for slot_id in slot_ids:
                shift = all_by_id.get(slot_id.rpartition('__')[0])
                if shift and datetime.fromisoformat(shift['start_time']) < span_end and \
                        datetime.fromisoformat(shift['end_time']) > span_start:
                    edge_work[staff_id].add(shift['id'])
    for member in pinned_window['staff']:
        person = member['id']
        if person in movable:
            continue
        for shift_id in worked.get(person, ()):
            shift = by_id[shift_id]
            shift['mandatory_staff'] = sorted(set(shift.get('mandatory_staff') or []) | {person})
        windows = []
        for w in member.get('availability') or []:
            ws, we = datetime.fromisoformat(w['start_time']), datetime.fromisoformat(w['end_time'])
            if ws < span_start:
                windows.append({**w, 'end_time': min(we, span_start).isoformat()})
            if we > span_end:
                windows.append({**w, 'start_time': max(ws, span_end).isoformat()})
        for shift_id in edge_work.get(person, ()):
            shift = all_by_id[shift_id]
            windows.append({'start_time': shift['start_time'], 'end_time': shift['end_time']})
        if member.get('availability'):
            member['availability'] = sorted(windows, key=lambda w: w['start_time'])
    return pinned_window


def over_hours_staff(window: dict, incumbent_local: dict, free: set[str]) -> set[str]:
    """People over their paid-hours cap (shift weight) in a pay week that touches the free shifts: with carry-over c the cap is
    max_hours x (1 + c) for one week and max_hours x 2 for two weeks in a row."""
    shifts = {s['id']: s for s in window['shifts']}
    anchor = datetime.fromisoformat(window['rules'].get('cycle_anchor_date', window['metadata']['start_date']))
    carry = float(window['rules'].get('hours_carry_over') or 0)
    free_weeks = {(datetime.fromisoformat(shifts[s]['start_time']) - anchor).days // 7 for s in free}
    hours: dict[tuple[str, int], float] = defaultdict(float)
    for slots in incumbent_local['assignments_by_day'].values():
        for staff_id, slot_ids in slots.items():
            for slot_id in slot_ids:
                shift = shifts.get(slot_id.rpartition('__')[0])
                if shift is None or shift['capacity_exempt'].get('hours'):
                    continue
                start = datetime.fromisoformat(shift['start_time'])
                paid = shift.get('weight') or (datetime.fromisoformat(shift['end_time']) - start).total_seconds() / 3600
                hours[(staff_id, (start - anchor).days // 7)] += paid
    max_hours = {m['id']: m.get('max_hours') or 0 for m in window['staff']}
    over = set()
    for (staff_id, week), h in hours.items():
        cap = max_hours.get(staff_id)
        if not cap or week not in free_weeks and week + 1 not in free_weeks:
            continue
        two_weeks = h + hours.get((staff_id, week + 1), 0)
        if h > cap * (1 + carry) + 1e-6 or (carry and two_weeks > 2 * cap + 1e-6):
            over.add(staff_id)
    return over
