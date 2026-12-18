"""PATH on the exported production model: rounds of disjoint neighbourhoods solved in parallel by CP-SAT, then merged.

A round is a set of week ranges. Every range is re-solved from the same incumbent in its own process (forked, so the
model is loaded once). The results are then merged one by one into the incumbent; each merge is re-evaluated on the
full production model and kept only if every hard constraint holds and the objective vector improves
lexicographically. Rounds repeat for --sweeps sweeps.

    python tools/hx_path.py --model runs/hx/full --input data/raw/ukg_poc_input_24w.json \
        --start runs/prod/t300-s0/output.json --out runs/hx/path1 \
        --rounds "0-1|2-3|4-5|6-7|8-9|10-11|12-13|14-15;..." --jobs 12 --workers 8 --seconds 60
"""

import argparse
import json
import multiprocessing as mp
import random
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent / 'path')]
from hx_cpsat import Graph, objective_vector, solve_lex, violated  # noqa: E402
from hx_lns import lex_better, to_assignment, to_schedule  # noqa: E402
from window import plan_start, week_of  # noqa: E402

STATE: dict = {}


def over_hours_staff() -> set[str]:
    """Staff whose weekly-hours violation term is positive in the current incumbent."""
    g, vals = STATE['graph'], STATE['vals']
    prefix, suffix = 'max_hours_per_week:weekly_', '_violation'
    return {name[len(prefix):-len(suffix)] for name, o in zip(g.objective_names, g.objectives)
            if name.startswith(prefix) and name.endswith(suffix) and name != prefix[:-1] + suffix and vals[o] > 0}


def free_set(first: int, last: int, share: float, seed: int, focus: bool) -> set[int]:
    g, week = STATE['graph'], STATE['week']
    movable = None
    if share < 1 or focus:
        rng = random.Random(seed)
        movable = set(rng.sample(STATE['staff'], int(share * len(STATE['staff'])))) if share < 1 else set()
        if focus:
            movable |= over_hours_staff()
    return {d for d, (s, slot) in g.decision_of.items()
            if (w := week.get(slot.rpartition('__')[0])) is not None and first <= w < last
            and (movable is None or s in movable)}


def job(task: tuple) -> tuple:
    first, last, share, seed, seconds, workers, focus = task
    free = free_set(first, last, share, seed, focus)
    t0 = time.monotonic()
    if STATE['deadline'] and time.monotonic() + seconds > STATE['deadline']:
        return first, last, free, None, 0.0, 'past the deadline'
    try:
        new = solve_lex(STATE['graph'], STATE['vals'], free, STATE['assignment'], seconds, workers, log=lambda m: None,
                        floors=STATE['floors'])
    except Exception as exc:  # noqa: BLE001 - report and continue with the other neighbourhoods
        return first, last, free, None, time.monotonic() - t0, repr(exc)[:300]
    on = None if new is None else {d for d in free if d in new}
    return first, last, free, on, time.monotonic() - t0, ''


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--start', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--rounds', required=True,
                        help='rounds separated by ";", week ranges in a round by "|"; a round may start with '
                             '"<share>@" to free only that share of the staff, e.g. 0.7@0-1|3-4, or "focus<share>@" to '
                             'free the staff over their weekly hours cap plus that share of the rest')
    parser.add_argument('--sweeps', type=int, default=1)
    parser.add_argument('--jobs', type=int, default=8)
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--seconds', type=float, default=60)
    parser.add_argument('--share', type=float, default=1.0)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--deadline', type=float, default=0, help='stop after this many seconds (0: no limit)')
    parser.add_argument('--floors', default='', help='objective=value pairs known to be optimal, e.g. '
                                                     'total_uncovered_shifts_priority_1=1,capacity_deviation=0')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    log_file = (args.out / 'path.log').open('a')
    t0 = time.monotonic()
    STATE['deadline'] = t0 + args.deadline if args.deadline else 0
    STATE['floors'] = {k: float(v) for k, v in (x.split('=') for x in args.floors.split(',') if x)}

    def log(message: str) -> None:
        line = f'[{time.monotonic() - t0:7.0f}s] {message}'
        print(line, flush=True)
        log_file.write(line + '\n')
        log_file.flush()

    raw = json.loads(args.input.read_text())
    start = plan_start(raw)
    STATE['week'] = {s['id']: week_of(s, start) for s in raw['shifts']}
    day_of = {s['id']: s['start_time'][:10] for s in raw['shifts']}
    graph = Graph(args.model)
    STATE['graph'] = graph
    STATE['staff'] = sorted({s for s, _ in graph.decision_of.values()})
    assignment, _ = to_assignment(graph, json.loads(args.start.read_text()))
    vals = graph.evaluate(assignment)
    vec = objective_vector(graph, vals)
    names = graph.objective_names
    log(f'start: violated {len(violated(graph, vals))}, head {vec[:8]}')
    progress = (args.out / 'progress.jsonl').open('a')
    progress.write(json.dumps({'t': round(time.monotonic() - t0, 1), 'head': vec[:8]}) + '\n')
    rounds = []
    for spec in args.rounds.split(';'):
        share, _, spec = spec.rpartition('@')
        focus = share.startswith('focus')
        share = share.removeprefix('focus')
        rounds.append((float(share) if share else args.share, focus,
                       [tuple(int(x) for x in w.split('-')) for w in spec.split('|')]))
    seed = args.seed
    for sweep in range(args.sweeps):
        for r, (share, focus, ranges) in enumerate(rounds):
            if STATE['deadline'] and time.monotonic() + args.seconds > STATE['deadline']:
                break
            STATE['vals'], STATE['assignment'] = vals, assignment
            tasks = []
            for first, last in ranges:
                seed += 1
                tasks.append((first, last, share, seed, args.seconds, args.workers, focus))
            with mp.get_context('fork').Pool(min(args.jobs, len(tasks))) as pool:
                results = pool.map(job, tasks, chunksize=1)
            accepted = 0
            for first, last, free, on, took, err in results:
                if on is None:
                    log(f'  w{first}-{last}: no solution ({took:.0f}s) {err}')
                    continue
                new = (assignment - free) | on
                if new == assignment:
                    continue
                nodes = graph.dirty(free)
                trial = list(vals)
                graph.reevaluate(trial, nodes, new)
                new_vec = objective_vector(graph, trial)
                bad = violated(graph, trial)
                diff = next(((n, a, b) for n, a, b in zip(names, vec, new_vec) if a != b), None)
                if not bad and lex_better(new_vec, vec):
                    assignment, vals, vec = new, trial, new_vec
                    accepted += 1
                    log(f'  w{first}-{last}: ACCEPT {diff} ({took:.0f}s)')
                else:
                    log(f'  w{first}-{last}: keep {diff} violated={len(bad)} ({took:.0f}s)')
            (args.out / 'output.json').write_text(json.dumps(to_schedule(graph, assignment, day_of)))
            progress.write(json.dumps({'t': round(time.monotonic() - t0, 1), 'head': vec[:8]}) + '\n')
            progress.flush()
            log(f'sweep {sweep} round {r}: {accepted}/{len(ranges)} accepted, head {vec[:8]}')
    final = graph.evaluate(assignment)
    log(f'final check: violated {len(violated(graph, final))}, head {objective_vector(graph, final)[:8]}')
    (args.out / 'final.json').write_text(json.dumps({'objective': dict(zip(names, objective_vector(graph, final)))}))


if __name__ == '__main__':
    main()
