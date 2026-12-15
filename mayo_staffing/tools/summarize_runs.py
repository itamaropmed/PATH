"""Summarize production runs: final lexicographic vector, KPIs, scoring, validation and convergence over time.

    python3 tools/summarize_runs.py runs/prod > runs/prod/summary.json
"""

import json
import re
import sys
from pathlib import Path

PER_STAFF = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')


def family(name: str) -> str:
    return PER_STAFF.sub('*', name)


def grouped(names: list, values: list) -> dict:
    """Objective families in lexicographic order, summed over staff."""
    out: dict = {}
    for name, value in zip(names, values):
        key = family(name)
        out[key] = out.get(key, 0) + (value or 0)
    return out


def first_difference(a: list, b: list) -> int:
    return next((i for i, (x, y) in enumerate(zip(a, b)) if abs((x or 0) - (y or 0)) > 1e-9), -1)


def summarize(run: Path) -> dict:
    names = json.loads((run / 'objective_names.json').read_text())
    trace = [json.loads(line) for line in (run / 'progress.jsonl').read_text().splitlines() if line.strip()]
    result = json.loads((run / 'result.json').read_text())
    final = [result['objective'].get(n) for n in names]
    groups = grouped(names, final)
    last_change = 0.0
    for prev, cur in zip(trace, trace[1:]):
        if first_difference(prev['obj'], cur['obj']) >= 0:
            last_change = cur['t']
    curve = []
    for tick in trace:
        g = grouped(names, tick['obj'])
        curve.append({
            't': tick['t'],
            'uncovered_p1_p2_p3': [g.get(f'total_uncovered_shifts_priority_{p}') for p in (1, 2, 3)],
            'missing_p3': g.get('total_missing_shifts_priority_3'),
            'weekly_hours_violation': g.get('max_hours_per_week:weekly_violation'),
        })
    score_path = run / 'prod_score.json'
    score = json.loads(score_path.read_text()) if score_path.exists() else {}
    validate_path = run / 'validate.json'
    validation = json.loads(validate_path.read_text()) if validate_path.exists() else {}
    return {
        'run': run.name,
        'status': result['status'],
        'time_limit_s': result['time_limit_s'],
        'seed': result['seed'],
        'wall_s': result['wall_s'],
        'solve_s_traced': trace[-1]['t'] if trace else None,
        'last_improvement_s': last_change,
        'kpis': result['kpis'],
        'final_families': groups,
        'final_vector': final,
        'scored_feasible': score.get('feasible'),
        'scored_broken': score.get('broken_hard_constraints'),
        'validation': validation.get('hard_violations'),
        'coverage': validation.get('coverage'),
        'curve': curve,
    }


def main() -> None:
    root = Path(sys.argv[1])
    runs = sorted(p for p in root.iterdir() if (p / 'result.json').exists() and (p / 'progress.jsonl').exists())
    print(json.dumps([summarize(r) for r in runs], indent=1))


if __name__ == '__main__':
    main()
