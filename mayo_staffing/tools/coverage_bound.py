"""Lower bound on unfilled shifts: CP-SAT over the 24 weeks with only hard rules, minimizing uncovered shifts by priority.

Every constraint kept here is a hard rule of the production model, so the optimum of this relaxation can't be worse
than production's: its proven bound is a lower bound on production's uncovered counts.

    python tools/coverage_bound.py --input data/raw/ukg_poc_input_24w.json --check runs/prod/t300-s0/output.json \
        --out runs/bound/level2 --level 2 --time 900 --workers 32
"""

import argparse
import json
import time
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from ortools.sat.python import cp_model
from validate import hours, inside, skills_ok, sub_shifts, ts

PRIORITIES = (1, 2, 3)


def eligible(person: dict, shift: dict, position: dict) -> bool:
    start, end = ts(shift['start_time']), ts(shift['end_time'])
    lengths = person.get('possible_durations') or []
    return (
        skills_ok(set(person['skills']), position)
        and not (lengths and all(abs(hours(shift) - h) > 0.01 for h in lengths))
        and not (person.get('availability') and not inside(person['availability'], start, end))
        and not any(
            p.get('status') == 'APPROVED' and ts(p['start_time']) < end and start < ts(p['end_time'])
            for p in person.get('pto', [])
        )
    )


def coverage_counts(raw: dict, owners: dict[str, int]) -> dict[str, int]:
    """Uncovered (an empty position group) and missing (unfilled headcount) by priority."""
    counts = {f'{kind}_p{p}': 0 for kind in ('uncovered', 'missing') for p in PRIORITIES}
    for shift in raw['shifts']:
        for k, (_, headcount) in enumerate(sub_shifts(shift)):
            n = owners.get(f'{shift["id"]}__{k}', 0)
            counts[f'missing_p{shift["priority"]}'] += max(0, headcount - n)
            counts[f'uncovered_p{shift["priority"]}'] += n == 0
    return counts


def schedule_owners(schedule: dict) -> dict[str, int]:
    owners: dict[str, int] = defaultdict(int)
    for by_staff in schedule['assignments_by_day'].values():
        for slot_ids in by_staff.values():
            for slot_id in slot_ids:
                owners[slot_id] += 1
    return owners


def applies(dep: dict, person: dict) -> bool:
    scope = dep.get('applies_to')
    if not scope:
        return True
    ids, groups = scope.get('staff_ids'), scope.get('policy_groups')
    return (ids is not None and person['id'] in ids) or (groups is not None and person.get('policy_group') in groups)


def build(raw: dict, level: int):
    model = cp_model.CpModel()
    staff = raw['staff']
    shifts = {s['id']: s for s in raw['shifts']}
    x: dict[tuple[str, str], cp_model.IntVar] = {}
    by_person_shift: dict[tuple[str, str], list] = defaultdict(list)
    uncovered = {p: [] for p in PRIORITIES}
    missing = {p: [] for p in PRIORITIES}
    for shift in raw['shifts']:
        pinned = set(shift.get('mandatory_staff') or [])
        for k, (position, headcount) in enumerate(sub_shifts(shift)):
            slot = f'{shift["id"]}__{k}'
            assigned = []
            for person in staff:
                if person['id'] in pinned or eligible(person, shift, position):
                    var = model.NewBoolVar('')
                    x[(person['id'], slot)] = var
                    by_person_shift[(person['id'], shift['id'])].append(var)
                    assigned.append(var)
            model.Add(sum(assigned) <= headcount)
            empty = model.NewBoolVar('')
            model.Add(sum(assigned) >= 1).OnlyEnforceIf(empty.Not())
            model.Add(sum(assigned) == 0).OnlyEnforceIf(empty)
            uncovered[shift['priority']].append(empty)
            missing[shift['priority']].append(headcount - sum(assigned))
        for person_id in pinned:
            model.Add(sum(by_person_shift[(person_id, shift['id'])]) >= 1)

    works: dict[tuple[str, str], cp_model.IntVar] = {}
    for (person_id, shift_id), vars_ in by_person_shift.items():
        var = model.NewBoolVar('')
        model.Add(sum(vars_) == var)
        works[(person_id, shift_id)] = var

    by_person: dict[str, list[str]] = defaultdict(list)
    for person_id, shift_id in works:
        by_person[person_id].append(shift_id)
    for person_id, shift_ids in by_person.items():
        shift_ids.sort(key=lambda s: shifts[s]['start_time'])
        for i, a_id in enumerate(shift_ids):
            a = shifts[a_id]
            a_end = ts(a['end_time'])
            for b_id in shift_ids[i + 1:]:
                b = shifts[b_id]
                b_start = ts(b['start_time'])
                if b_start >= a_end + timedelta(hours=max(a.get('min_gap_hours') or 0, 0)):
                    break
                if b_start < a_end:
                    clash = not (a['overlap'].get('allowed') or b['overlap'].get('allowed'))
                else:
                    both_pinned = person_id in (a.get('mandatory_staff') or []) and \
                        person_id in (b.get('mandatory_staff') or [])
                    clash = not b.get('rest_period_exempt') and not both_pinned
                if clash:
                    model.AddBoolOr([works[(person_id, a_id)].Not(), works[(person_id, b_id)].Not()])

    if level >= 2:
        for group in raw['rules'].get('linked_shift_groups', []):
            members = group['shift_ids']
            for person in staff:
                vars_ = [works.get((person['id'], m)) for m in members]
                if group['level'] == 'required':
                    present = [v for v in vars_ if v is not None]
                    if len(present) < len(vars_):
                        for v in present:
                            model.Add(v == 0)
                    else:
                        for v in present[1:]:
                            model.Add(v == present[0])
                elif group['level'] == 'forbidden' and all(v is not None for v in vars_):
                    model.AddBoolOr([v.Not() for v in vars_])
        for dep in raw['rules'].get('shift_group_dependencies', []):
            if dep['level'] not in ('required', 'forbidden'):
                continue
            for person in staff:
                if not applies(dep, person):
                    continue
                sources = [works[(person['id'], s)] for s in dep['source_shift_ids'] if (person['id'], s) in works]
                targets = [works[(person['id'], t)] for t in dep['target_shift_ids'] if (person['id'], t) in works]
                if not sources:
                    continue
                if dep['level'] == 'forbidden':
                    for s in sources:
                        for t in targets:
                            model.AddBoolOr([s.Not(), t.Not()])
                else:
                    for s in sources:
                        model.AddBoolOr([s.Not(), *targets])

    if level >= 3:
        limit_by_group = {name: rules.get('max_consecutive_days') for name, rules in raw.get('policy_groups', {}).items()}
        default = raw['rules'].get('max_consecutive_days')
        default_limit = default.get('value') if isinstance(default, dict) else default
        for person_id, shift_ids in by_person.items():
            person = next(p for p in staff if p['id'] == person_id)
            limit = limit_by_group.get(person.get('policy_group'))
            limit = limit.get('value') if isinstance(limit, dict) else limit
            limit = limit or default_limit
            if not limit:
                continue
            by_day: dict = defaultdict(list)
            for s in shift_ids:
                if not shifts[s]['capacity_exempt'].get('days'):
                    by_day[ts(shifts[s]['start_time']).date()].append(works[(person_id, s)])
            day_var = {}
            for day, vars_ in by_day.items():
                v = model.NewBoolVar('')
                model.AddMaxEquality(v, vars_)
                day_var[day] = v
            for day in day_var:
                window = [day_var.get(day + timedelta(days=i)) for i in range(limit + 1)]
                window = [v for v in window if v is not None]
                if len(window) > limit:
                    model.Add(sum(window) <= limit)
    if level >= 4:
        add_hours_caps(model, raw, works, by_person, shifts)
    return model, x, uncovered, missing


def add_hours_caps(model, raw: dict, works: dict, by_person: dict, shifts: dict) -> None:
    """The hard caps carry-over brings: floor(max_hours x (1 + c)) per pay week and floor(max_hours x 2) per pay
    fortnight, counted from the cycle anchor. Hours are the paid weight of the shift, and a shift counts in the
    window it starts in. People with their own carry-over setting are left uncapped, so the bound stays valid."""
    carry = float(raw['rules'].get('hours_carry_over') or 0)
    if not carry:
        return
    anchor = ts(raw['rules']['cycle_anchor_date'])
    staff = {p['id']: p for p in raw['staff']}
    for person_id, shift_ids in by_person.items():
        person = staff[person_id]
        if person.get('hours_carry_over') is not None or not person.get('max_hours'):
            continue
        weekly: dict[int, list] = defaultdict(list)
        for s in shift_ids:
            shift = shifts[s]
            if shift['capacity_exempt'].get('hours'):
                continue
            paid = int(round(10 * (shift.get('weight') or hours(shift))))
            weekly[(ts(shift['start_time']) - anchor).days // 7].append(paid * works[(person_id, s)])
        week_cap = 10 * int(person['max_hours'] * (1 + carry))
        fortnight_cap = 10 * int(person['max_hours'] * 2)
        for week, terms in weekly.items():
            model.Add(sum(terms) <= week_cap)
        for fortnight in {w // 2 for w in weekly}:
            terms = weekly.get(2 * fortnight, []) + weekly.get(2 * fortnight + 1, [])
            model.Add(sum(terms) <= fortnight_cap)


def write_schedule(raw: dict, x: dict, solver: cp_model.CpSolver, path: Path) -> None:
    """The solver's assignment in the Gen2 output shape, so the production model can score it."""
    day_of = {s['id']: s['start_time'][:10] for s in raw['shifts']}
    by_day: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for (person_id, slot), var in x.items():
        if solver.Value(var):
            by_day[day_of[slot.rpartition('__')[0]]][person_id].append(slot)
    path.write_text(json.dumps({'assignments_by_day': {d: dict(v) for d, v in sorted(by_day.items())}}))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--check', type=Path, help='a schedule whose coverage counts to print, for comparison')
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--level', type=int, default=2, help='1 assignment+rest, 2 +linked groups/deps, 3 +consecutive days, 4 +hours caps')
    parser.add_argument('--time', type=float, default=600)
    parser.add_argument('--workers', type=int, default=16)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    raw = json.loads(args.input.read_text())
    result: dict = {'level': args.level}
    if args.check:
        result['check'] = coverage_counts(raw, schedule_owners(json.loads(args.check.read_text())))
        print('check', result['check'], flush=True)
    t0 = time.monotonic()
    model, x, uncovered, missing = build(raw, args.level)
    result['build_s'] = round(time.monotonic() - t0, 1)
    result['vars'] = len(x)
    print('built', result['build_s'], 's,', len(x), 'assignment vars', flush=True)
    stages = []
    for p in PRIORITIES:
        stages.append((f'uncovered_p{p}', sum(uncovered[p])))
    for p in PRIORITIES:
        stages.append((f'missing_p{p}', sum(missing[p])))
    result['stages'] = {}
    for name, expr in stages:
        model.Minimize(expr)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = args.time
        solver.parameters.num_workers = args.workers
        status = solver.Solve(model)
        best, bound = solver.ObjectiveValue(), solver.BestObjectiveBound()
        result['stages'][name] = {'status': solver.StatusName(status), 'best': best, 'bound': bound,
                                  'wall_s': round(solver.WallTime(), 1)}
        print(name, result['stages'][name], flush=True)
        (args.out / 'result.json').write_text(json.dumps(result, indent=1))
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            write_schedule(raw, x, solver, args.out / 'schedule.json')
        if status != cp_model.OPTIMAL or name == 'uncovered_p3':
            break
        model.Add(expr <= round(best))


if __name__ == '__main__':
    main()
