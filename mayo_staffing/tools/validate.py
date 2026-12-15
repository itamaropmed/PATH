"""Independent check of a Gen2 staffing schedule against its input, without the production engine.

Hard checks: sub-shift validity and headcount, skills, shift lengths, availability and approved PTO, overlap, rest gaps,
mandatory pins, linked shift groups. Also reports coverage by priority and paid hours per pay week.
The production objective vector (tools/prod_score.py) stays the reference for comparing schedules.

    python tools/validate.py --input data/raw/ukg_poc_input_24w.json --schedule data/raw/ukg_poc_output_24w.json
"""

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

EPS = 1e-6


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def hours(shift: dict) -> float:
    return (ts(shift['end_time']) - ts(shift['start_time'])).total_seconds() / 3600


def skills_ok(staff_skills: set[str], demand: dict) -> bool:
    need = set(demand.get('skills') or [])
    if not need:
        return True
    return need <= staff_skills if demand.get('skills_mode') == 'all' else bool(need & staff_skills)


def inside(windows: list[dict], start: datetime, end: datetime) -> bool:
    return any(ts(w['start_time']) <= start and end <= ts(w['end_time']) for w in windows)


def sub_shifts(shift: dict) -> list[tuple[dict, int]]:
    """Interchangeable positions grouped as the production converter does: (position, headcount) per index."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for position in shift['staff_demand']:
        preferred = position.get('preferred_skills') or {}
        key = (
            position.get('role') or '',
            tuple(sorted(position.get('skills') or [])),
            position.get('skills_mode') or '',
            bool(position.get('is_required', True)),
            tuple(sorted(preferred.get('skills') or [])),
        )
        groups[key].append(position)
    return [(groups[k][0], len(groups[k])) for k in sorted(groups)]


def pay_week(day: datetime, anchor: datetime) -> int:
    return (day.date() - anchor.date()).days // 7


def validate(raw: dict, schedule: dict) -> dict:
    shifts = {s['id']: s for s in raw['shifts']}
    staff = {p['id']: p for p in raw['staff']}
    anchor = ts(raw['rules'].get('cycle_anchor_date', raw['metadata']['start_date']))
    issues: dict[str, list] = defaultdict(list)
    owners: dict[str, list[str]] = defaultdict(list)
    subs = {sid: sub_shifts(s) for sid, s in shifts.items()}
    work: dict[str, list[dict]] = defaultdict(list)

    for by_staff in schedule['assignments_by_day'].values():
        for staff_id, slot_ids in by_staff.items():
            person = staff.get(staff_id)
            if person is None:
                issues['unknown_staff'].append(staff_id)
                continue
            for slot_id in slot_ids:
                shift_id, _, index = slot_id.rpartition('__')
                shift = shifts.get(shift_id)
                if shift is None or not index.isdigit() or int(index) >= len(subs[shift_id]):
                    issues['unknown_slot'].append(slot_id)
                    continue
                position, headcount = subs[shift_id][int(index)]
                if staff_id in owners[slot_id]:
                    issues['assigned_twice_to_same_shift'].append(f'{staff_id}|{slot_id}')
                owners[slot_id].append(staff_id)
                if len(owners[slot_id]) == headcount + 1:
                    issues['over_headcount'].append(slot_id)
                work[staff_id].append(shift)
                start, end = ts(shift['start_time']), ts(shift['end_time'])
                if not skills_ok(set(person['skills']), position):
                    issues['missing_skill'].append(f'{staff_id}|{slot_id}')
                lengths = person.get('possible_durations') or []
                if lengths and all(abs(hours(shift) - h) > 0.01 for h in lengths):
                    issues['length_not_allowed'].append(f'{staff_id}|{slot_id}')
                if person.get('availability') and not inside(person['availability'], start, end):
                    issues['outside_availability'].append(f'{staff_id}|{slot_id}')
                if any(
                    p.get('status') == 'APPROVED' and ts(p['start_time']) < end and start < ts(p['end_time'])
                    for p in person.get('pto', [])
                ):
                    issues['during_pto'].append(f'{staff_id}|{slot_id}')

    weekly_hours: dict[tuple[str, int], float] = defaultdict(float)
    for staff_id, worked in work.items():
        worked.sort(key=lambda s: s['start_time'])
        ids = {s['id'] for s in worked}
        for s in worked:
            if not s['capacity_exempt'].get('hours'):
                weekly_hours[(staff_id, pay_week(ts(s['start_time']), anchor))] += hours(s)
        for i, a in enumerate(worked):
            a_end = ts(a['end_time'])
            for b in worked[i + 1 :]:
                b_start = ts(b['start_time'])
                if b_start >= a_end + timedelta(hours=max(a.get('min_gap_hours') or 0, 0)):
                    break
                if b_start < a_end:
                    if not (a['overlap'].get('allowed') or b['overlap'].get('allowed')):
                        issues['overlap'].append(f'{staff_id}|{a["id"]}|{b["id"]}')
                elif not (a.get('rest_period_exempt') or b.get('rest_period_exempt')):
                    issues['rest_gap'].append(f'{staff_id}|{a["id"]}|{b["id"]}')
        for group in raw['rules'].get('linked_shift_groups', []):
            members = set(group['shift_ids'])
            taken = members & ids
            if group['level'] == 'forbidden' and taken == members:
                issues['linked_forbidden'].append(f'{staff_id}|{sorted(members)[0]}')
            elif group['level'] == 'required' and taken and taken != members:
                issues['linked_required_partial'].append(f'{staff_id}|{sorted(members)[0]}')

    assigned_by_shift: dict[str, set[str]] = defaultdict(set)
    for slot_id, staff_ids in owners.items():
        assigned_by_shift[slot_id.rpartition('__')[0]].update(staff_ids)
    for shift in raw['shifts']:
        for staff_id in shift.get('mandatory_staff') or []:
            if staff_id not in assigned_by_shift[shift['id']]:
                issues['mandatory_pin_missing'].append(f'{staff_id}|{shift["id"]}')

    slots = Counter()
    filled = Counter()
    for shift in raw['shifts']:
        for k, (_, headcount) in enumerate(subs[shift['id']]):
            slots[shift['priority']] += headcount
            filled[shift['priority']] += min(headcount, len(owners.get(f'{shift["id"]}__{k}', [])))
    over_cap = sum(
        1 for (staff_id, _), h in weekly_hours.items() if h > staff[staff_id]['max_hours'] * 1.2 + EPS
    )
    return {
        'hard_violations': {k: len(v) for k, v in sorted(issues.items())},
        'examples': {k: v[:5] for k, v in sorted(issues.items())},
        'coverage': {
            'slots': sum(slots.values()),
            'filled': sum(filled.values()),
            'by_priority': {p: f'{filled[p]}/{slots[p]}' for p in sorted(slots)},
        },
        'pay_weeks_over_1.2x_max_hours': over_cap,
        'staff_used': len(work),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--schedule', required=True, type=Path)
    args = parser.parse_args()
    report = validate(json.loads(args.input.read_text()), json.loads(args.schedule.read_text()))
    print(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
