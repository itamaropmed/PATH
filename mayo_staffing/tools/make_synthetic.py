"""Write a small, fully synthetic Gen2 staffing input with the same schema and rule types as the Mayo CT input.

    python tools/make_synthetic.py --out examples/synthetic_2w.json --weeks 2 --staff 16 --seed 7
"""

import argparse
import json
import random
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

SITE = 'site-synthetic'
SKILLS = [f'S{i}' for i in range(1, 9)]
PATTERNS = [
    ('day-8', 7, 30, 8.5, 'weekday', ['8.5h (8h paid)', 'day', 'weekday'], 3),
    ('day-10', 7, 0, 10.5, 'weekday', ['10.5h (10h paid)', 'day', 'weekday'], 1),
    ('day-12', 7, 0, 12.5, 'all', ['12.5h (12h paid)', 'day'], 2),
    ('night-12', 19, 0, 12.5, 'all', ['12.5h (12h paid)', 'night'], 2),
    ('oncall-3.5', 17, 0, 3.5, 'weekday', ['3.5h (3.5h paid)', 'on_call', 'on_call_3.5h'], 3),
]
POLICY_GROUPS = {
    'group-8-10': {},
    'group-12h-0.9': {'max_shifts_per_cycle': 3, 'max_consecutive_days': 3},
}


def sid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128)))


def shift(rng, pattern, day: date, skill: str, heads: int) -> dict:
    name, hour, minute, length, _, tags, priority = pattern
    start = datetime(day.year, day.month, day.day, hour, minute)
    on_call = 'on_call' in tags
    tags = list(tags) + (['weekend'] if day.weekday() >= 5 else [])
    return {
        'id': f'{name}-{skill}-{day.isoformat()}',
        'start_time': start.isoformat(),
        'end_time': (start + timedelta(hours=length)).isoformat(),
        'site_id': SITE,
        'required_skills': [],
        'priority': priority,
        'staff_demand': [
            {'role': None, 'skills': [skill], 'skills_mode': 'any', 'is_required': True,
             'capacity_cost': {}, 'contributions': {}}
        ] * heads,
        'tags': tags,
        'type': None,
        'block_id': f'block-{name}',
        'continuity_keys': {},
        'weight': length,
        'preferred_staff': [],
        'preferred_skills': [],
        'unpreferred_staff': [],
        'mandatory_staff': [],
        'demands': {},
        'overlap': {'allowed': False, 'exceptions': []},
        'capacity_exempt': {'hours': on_call, 'shifts': on_call, 'days': on_call, 'fairness': False},
        'min_gap_hours': 0.0 if on_call else (11.5 if length >= 12 else 10.0),
        'rest_period_exempt': on_call,
    }


def person(rng, start: date, end: date, twelve: bool) -> dict:
    skills = rng.sample(SKILLS, rng.randint(3, 6))
    return {
        'id': sid(rng),
        'discipline': 'TECH',
        'fte': 1.0,
        'max_hours': 36 if twelve else 40,
        'hours_carry_over': None,
        'min_capacity_hours': None,
        'min_capacity_cycle_days': 7,
        'skills': skills,
        'sites': [SITE],
        'capacity': {},
        'availability': [{'start_time': f'{start}T00:00:00', 'end_time': f'{end + timedelta(days=2)}T00:00:00'}],
        'prefer_block_continuity': None,
        'prefer_consecutive_days': None,
        'max_consecutive_per_type': None,
        'fairness_per_type': {},
        'rolling_hours_per_type': None,
        'preferred_durations': [],
        'preferred_position_roles': [],
        'mandatory_shift_groups': [],
        'policy_group': 'group-12h-0.9' if twelve else 'group-8-10',
        'rule_strictness': {},
        'priority': 1,
        'possible_durations': [12.5, 3.5] if twelve else [8.5, 10.5, 3.5],
        'weekday_preferences': {},
        'weekday_hour_windows': {},
        'pto': [],
    }


def build(weeks: int, n_staff: int, seed: int) -> dict:
    rng = random.Random(seed)
    start = date(2030, 1, 2)
    end = start + timedelta(days=7 * weeks - 1)
    staff = [person(rng, start, end, twelve=i % 3 == 0) for i in range(n_staff)]
    for p in rng.sample(staff, max(1, n_staff // 8)):
        day = start + timedelta(days=rng.randrange(7 * weeks))
        p['pto'].append({'start_time': f'{day}T00:00:00', 'end_time': f'{day + timedelta(days=1)}T00:00:00',
                         'status': 'APPROVED'})
    shifts = []
    for d in range(7 * weeks):
        day = start + timedelta(days=d)
        weekend = day.weekday() >= 5
        for pattern in PATTERNS:
            if pattern[4] == 'weekday' and weekend:
                continue
            for skill in rng.sample(SKILLS, 2 if pattern[0].startswith('day') else 1):
                shifts.append(shift(rng, pattern, day, skill, 2 if pattern[0] == 'day-8' else 1))
    by_id = {s['id']: s for s in shifts}
    forbidden = [
        {'shift_ids': [a['id'], b['id']], 'level': 'forbidden', 'applies_only_to_policy_groups': None,
         'applies_to': None}
        for a in shifts if a['id'].startswith('day-12')
        for b in [by_id.get(a['id'].replace('day-12', 'night-12', 1))]
        if b
    ]
    return {
        'metadata': {'plan_id': sid(rng), 'plan_name': f'synthetic {weeks}w', 'start_date': str(start),
                     'end_date': str(end), 'allocation_model': 'clever'},
        'shifts': shifts,
        'staff': staff,
        'rules': {
            'max_hours_per_week': {'value': 40, 'strictness': 'strict'},
            'fairness_mode': 'allow_partial',
            'linked_shift_groups': forbidden,
            'shift_group_dependencies': [],
            'no_improve_stop_seconds': 20,
            'max_consecutive_days': {'value': 5, 'strictness': 'strict'},
            'shift_capacity_cycle_days': 7,
            'min_days_off_per_cycle': {'value': 2, 'strictness': 'flexible'},
            'max_shifts_per_cycle': {'value': 5, 'strictness': 'flexible'},
            'prefer_consecutive_days': {'value': 'indifferent', 'strictness': 'flexible'},
            'prefer_block_continuity': 'indifferent',
            'prefer_continuity': {},
            'prefer_consecutive_days_labels': [],
            'max_consecutive_per_type': {'night': 2},
            'fairness_per_type': {
                'on_call_3.5h': {'period_days': 14, 'upper_bound': {'value': 7, 'hard_constraint': False},
                                 'lower_bound': None},
            },
            'rolling_hours_per_type': {},
            'balance_modes': [],
            'cycle_start_day': 2,
            'cycle_anchor_date': str(start),
            'hours_carry_over': 0.2,
        },
        'policy_groups': POLICY_GROUPS,
        'baseline_plan': None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--weeks', type=int, default=2)
    parser.add_argument('--staff', type=int, default=16)
    parser.add_argument('--seed', type=int, default=7)
    args = parser.parse_args()
    data = build(args.weeks, args.staff, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=1))
    print(f'{args.out}: {len(data["shifts"])} shifts, {len(data["staff"])} staff')


if __name__ == '__main__':
    main()
