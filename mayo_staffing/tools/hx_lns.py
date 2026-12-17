"""PATH large-neighbourhood search on the exported production model, with CP-SAT as the sub-solver.

Each step frees the assignment decisions of one neighbourhood (a range of pay weeks, optionally only some of the
staff), re-solves it on the exact production model and keeps the result only if the full objective vector improves
lexicographically and every hard constraint still holds.

    python tools/hx_lns.py --model runs/hx/full --input data/raw/ukg_poc_input_24w.json \
        --start runs/prod/t300-s0/output.json --out runs/hx/lns1 --steps 0-4,4-8 --seconds 120 --workers 16
"""

import argparse
import json
import random
import sys
import time
from datetime import date
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent / 'path')]
from hx_cpsat import Graph, objective_vector, solve_lex, violated  # noqa: E402
from window import plan_start, week_of  # noqa: E402


def to_assignment(graph: Graph, schedule: dict) -> tuple[set[int], int]:
    chosen, missing = set(), 0
    for by_staff in schedule['assignments_by_day'].values():
        for staff_id, slots in by_staff.items():
            for slot in slots:
                d = graph.index_of.get((staff_id, slot))
                if d is None:
                    missing += 1
                else:
                    chosen.add(d)
    chosen |= {d for d, (_, slot) in graph.decision_of.items() if '_unavailable_period_' in slot}
    return chosen, missing


def to_schedule(graph: Graph, assignment: set[int], day_of: dict[str, str]) -> dict:
    out: dict[str, dict[str, list[str]]] = {}
    for d in sorted(assignment):
        staff_id, slot = graph.decision_of[d]
        if '_unavailable_period_' in slot:
            continue
        out.setdefault(day_of[slot.rpartition('__')[0]], {}).setdefault(staff_id, []).append(slot)
    return {'assignments_by_day': dict(sorted(out.items()))}


def lex_better(a: list[float], b: list[float]) -> bool:
    for x, y in zip(a, b):
        if x != y:
            return x < y
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--start', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--steps', default='', help='neighbourhoods as week ranges, e.g. 0-4,4-8 (empty: evaluate only)')
    parser.add_argument('--share', type=float, default=1.0, help='share of the staff free in each neighbourhood')
    parser.add_argument('--seconds', type=float, default=120)
    parser.add_argument('--workers', type=int, default=16)
    parser.add_argument('--seed', type=int, default=0)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    log_file = (args.out / 'lns.log').open('a')
    t0 = time.monotonic()

    def log(message: str) -> None:
        line = f'[{time.monotonic() - t0:7.0f}s] {message}'
        print(line, flush=True)
        log_file.write(line + '\n')
        log_file.flush()

    raw = json.loads(args.input.read_text())
    start = plan_start(raw)
    week = {s['id']: week_of(s, start) for s in raw['shifts']}
    day_of = {s['id']: s['start_time'][:10] for s in raw['shifts']}
    graph = Graph(args.model)
    log(f'model: {graph.n} expressions, {len(graph.constraints)} constraints, {len(graph.decision_of)} decisions')
    assignment, missing = to_assignment(graph, json.loads(args.start.read_text()))
    vals = graph.evaluate(assignment)
    vec = objective_vector(graph, vals)
    bad = violated(graph, vals)
    log(f'start: {len(assignment)} assignments ({missing} not in the model), {len(bad)} violated constraints, '
        f'head {dict(zip(graph.objective_names[:8], vec[:8]))}')
    for c in bad[:5]:
        log(f'  violated: {graph.constraint_names.get(c, c)}')
    rng = random.Random(args.seed)
    staff = sorted({s for s, _ in graph.decision_of.values()})
    for item in filter(None, args.steps.split(',')):
        first, last = (int(x) for x in item.split('-'))
        movable = set(staff) if args.share >= 1 else set(rng.sample(staff, int(args.share * len(staff))))
        free = {d for d, (s, slot) in graph.decision_of.items()
                if slot.rpartition('__')[0] in week and first <= week[slot.rpartition('__')[0]] < last
                and s in movable}
        log(f'step weeks {first}-{last}: {len(free)} free decisions')
        new = solve_lex(graph, vals, free, assignment, args.seconds, args.workers, log=log)
        if new is None:
            log('  no solution')
            continue
        changed = sorted(graph.dirty(free))
        trial = list(vals)
        graph.reevaluate(trial, changed, new)
        new_vec = objective_vector(graph, trial)
        new_bad = violated(graph, trial)
        better = lex_better(new_vec, vec) and not new_bad
        diff = next(((n, a, b) for n, a, b in zip(graph.objective_names, vec, new_vec) if a != b), None)
        log(f'  first change {diff}; violated {len(new_bad)} -> {"ACCEPT" if better else "keep"}')
        for c in new_bad[:5]:
            log(f'  violated: {graph.constraint_names.get(c, c)}')
        if better:
            assignment, vals, vec = new, trial, new_vec
            (args.out / 'output.json').write_text(json.dumps(to_schedule(graph, assignment, day_of)))
    (args.out / 'final.json').write_text(json.dumps({'objective': dict(zip(graph.objective_names, vec))}))
    log('done')


if __name__ == '__main__':
    main()
