"""Compare solver responses on aggregate numbers only (no patient- or provider-level fields).

Usage: python3 compare.py <label>=<response.json> [<label>=<response.json> ...]
"""

import json
import sys
from collections import Counter

VIOLATION_KEYS = (
    'mandatory_violations', 'not_with_violations', 'prefer_not_with', 'group_capacity_violations',
    'weekly_capacity_violations', 'max_treatments_with_gym_violations', 'provider_overlap_violations',
    'admin_meeting_overlap_violations', 'provider_time_window_violations',
)


def count(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, (list, dict)):
        return len(value)
    return value


def summarize(path):
    o = json.load(open(path))
    if 'violated_constraints' in o and 'treatments' not in o:
        return {'status': o.get('status'), 'violated_constraints': len(o.get('violated_constraints') or [])}
    treatments = o.get('treatments') or {}
    rows = list(treatments.values()) if isinstance(treatments, dict) else treatments
    patient_rows = [r for r in rows if r.get('patient_list')]
    days = Counter((p, str(r.get('start_time'))[:10]) for r in patient_rows for p in r['patient_list'])
    ob = o.get('objective') or {}
    md = o.get('optimization_metadata') or {}
    stats = o.get('stats') or {}
    out = {
        'objective_value': ob.get('objective_value'),
        'total_unfulfilled': ob.get('total_unfulfilled'),
        'best_bound': md.get('best_bound'),
        'optimality_gap': round(md['optimality_gap'], 4) if md.get('optimality_gap') is not None else None,
        'solver_wall_time_s': round(md['wall_time']) if md.get('wall_time') is not None else None,
        'scheduled_rows': len(rows),
        'patient_sessions': len(patient_rows),
        'group_sessions': sum(1 for r in patient_rows if r.get('session_type') == 'group'),
        'patients_scheduled': len({p for r in patient_rows for p in r['patient_list']}),
        'patient_days_used': len(days),
        'patient_days_with_3plus': sum(1 for n in days.values() if n >= 3),
        'sessions_without_provider': sum(1 for r in patient_rows if not r.get('provider_list')),
    }
    sq = stats.get('schedule_quality') or {}
    for k in ('billable_days', 'billable_days_rate', 'patient_days_with_treatments', 'total_patient_days', 'over_schedule_days'):
        if k in sq:
            v = sq[k]
            out['kpi_' + k] = round(v, 4) if isinstance(v, float) else count(v)
    for k in VIOLATION_KEYS:
        if k in stats:
            v = stats[k]
            out[k] = count(v.get('violations')) if isinstance(v, dict) else count(v)
    return out


def main():
    results = {}
    for arg in sys.argv[1:]:
        label, path = arg.split('=', 1)
        results[label] = summarize(path)
    keys = list(dict.fromkeys(k for r in results.values() for k in r))
    labels = list(results)
    width = max(len(k) for k in keys) + 2
    print('metric'.ljust(width) + ''.join(label[:22].rjust(24) for label in labels))
    for k in keys:
        print(k.ljust(width) + ''.join(str(results[label].get(k, '-'))[:22].rjust(24) for label in labels))


main()
