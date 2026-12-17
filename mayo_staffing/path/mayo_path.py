"""PATH on Mayo CT staffing: window passes with the production engine as path generator and a hypergraph master.

For each window, in the order given: build the window input around the incumbent; generate candidate schedules with
the production engine (one per seed, in parallel); score the incumbent in the window; let the master pick one block
per person from incumbent + candidates; score the master's schedule in the window with the production model and
keep it only if it is lexicographically better than the incumbent. After each pass the full schedule is scored with
the full production model.

    python path/mayo_path.py --input data/raw/ukg_poc_input_24w.json --start runs/prod/t300-s0/output.json \
        --out runs/path/p1 --windows 0-4,4-8,8-12,12-16,16-20,20-24 --cands 4 --threads 4 --time 90
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'tools')]

from master import solve  # noqa: E402
import random  # noqa: E402

from window import build_window, merge, over_hours_staff, pin_staff, plan_start, week_of  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

PYTHON = sys.executable


def lex_key(objective: dict, names: list[str]) -> list[float]:
    return [round(float(objective.get(n) or 0), 6) for n in names]


def better(a: list[float], b: list[float]) -> int:
    """-1 if a is lexicographically smaller, 1 if larger, 0 if equal."""
    for x, y in zip(a, b):
        if x != y:
            return -1 if x < y else 1
    return 0


def first_diff(a: dict, b: dict, names: list[str]) -> str:
    for n in names:
        if round(float(a.get(n) or 0), 6) != round(float(b.get(n) or 0), 6):
            return f'{n}: {b.get(n)} -> {a.get(n)}'
    return 'equal'


def run(cmd: list[str], log_path: Path) -> subprocess.Popen:
    return subprocess.Popen(cmd, stdout=log_path.open('w'), stderr=subprocess.STDOUT)


NO_TOKEN = 'No token available'


def run_all(commands: list[tuple[list[str], Path]], parallel: int) -> None:
    """Run the commands with at most `parallel` at a time (each holds one Hexaly license token); a command that
    found every token taken is run again a little later."""
    pending, running = list(commands), []
    while pending or running:
        while pending and len(running) < parallel:
            command = pending.pop(0)
            running.append((run(*command), command))
        time.sleep(1)
        still = []
        for process, command in running:
            if process.poll() is None:
                still.append((process, command))
            elif process.returncode and NO_TOKEN in command[1].read_text(errors='ignore'):
                time.sleep(random.uniform(5, 15))
                pending.append(command)
        running = still


def score_command(window_path: Path, schedule_path: Path, out: Path, log_path: Path) -> tuple[list[str], Path]:
    return [PYTHON, str(HERE.parent / 'tools/prod_score.py'), '--input', str(window_path), '--schedule',
            str(schedule_path), '--out', str(out)], log_path


def do_window(raw: dict, incumbent: dict, first: int, last: int, args, wdir: Path, log,
              unstable: set[str] = frozenset()) -> tuple[dict, set[str]] | None:
    """The accepted window schedule and its free shifts, or None when the incumbent stays."""
    wdir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    window, free, incumbent_local = build_window(raw, incumbent, first, last, args.context, unstable)
    window_path, inc_path = wdir / 'input.json', wdir / 'incumbent.json'
    window_path.write_text(json.dumps(window))
    inc_path.write_text(json.dumps(incumbent_local))
    commands = [score_command(window_path, inc_path, wdir / 'incumbent_score.json', wdir / 'incumbent_score.log')]
    staff_ids = sorted(m['id'] for m in window['staff'])
    over = over_hours_staff(window, incumbent_local, free) if args.focus else set()
    for k in range(args.cands):
        seed = args.seed + 101 * (k + 1) + first
        cdir = wdir / f'cand{k}'
        cand_input = window_path
        if args.subset < 1 and (k > 0 or args.focus):
            movable = over | set(random.Random(seed).sample(staff_ids, max(1, int(args.subset * len(staff_ids)))))
            cand_input = wdir / f'cand{k}_input.json'
            cand_input.write_text(json.dumps(pin_staff(window, incumbent_local, free, movable)))
        commands.append(([PYTHON, str(HERE.parent / 'tools/prod_run.py'), '--input', str(cand_input), '--out',
                          str(cdir), '--time', str(args.time), '--seed', str(seed), '--threads', str(args.threads),
                          '--no-improve-stop', '0'], wdir / f'cand{k}.log'))
    run_all(commands, args.parallel)
    generated = time.monotonic() - started
    inc_score = json.loads((wdir / 'incumbent_score.json').read_text())
    names = json.loads((wdir / 'cand0' / 'objective_names.json').read_text())
    candidates = [{'name': 'incumbent', 'schedule': incumbent_local, 'objective': inc_score['objective']}]
    for k in range(args.cands):
        cdir = wdir / f'cand{k}'
        if not (cdir / 'result.json').exists():
            log(f'  cand{k}: no result')
            continue
        result = json.loads((cdir / 'result.json').read_text())
        candidates.append({'name': f'cand{k}', 'schedule': json.loads((cdir / 'output.json').read_text()),
                           'objective': result['objective']})
        log(f'  w{first}-{last} cand{k}: {first_diff(result["objective"], inc_score["objective"], names)}')
    chosen = solve(window, free, candidates, names, log=lambda m: log('  ' + m))
    master_local = merge(incumbent_local, chosen['schedule'], free)
    (wdir / 'master.json').write_text(json.dumps(master_local))
    run_all([score_command(window_path, wdir / 'master.json', wdir / 'master_score.json', wdir / 'master_score.log')], 1)
    m_score = json.loads((wdir / 'master_score.json').read_text())
    verdict = better(lex_key(m_score['objective'], names), lex_key(inc_score['objective'], names))
    accepted = m_score.get('feasible') and verdict < 0
    log(f'  w{first}-{last} master vs incumbent: {first_diff(m_score["objective"], inc_score["objective"], names)}; '
        f'feasible={m_score.get("feasible")} broken={m_score.get("broken_hard_constraints")} '
        f'-> {"ACCEPT" if accepted else "keep incumbent"}; generate {generated:.0f}s, '
        f'total {time.monotonic() - started:.0f}s')
    summary = {'window': [first, last], 'accepted': bool(accepted), 'free_shifts': len(free),
               'generate_s': generated, 'total_s': time.monotonic() - started, 'sources': chosen['sources'],
               'master_levels': chosen['levels'],
               'incumbent_head': {n: inc_score['objective'].get(n) for n in names[:8]},
               'master_head': {n: m_score['objective'].get(n) for n in names[:8]}}
    (wdir / 'summary.json').write_text(json.dumps(summary, indent=1))
    return (chosen['schedule'], free) if accepted else None


def interior_ids(raw: dict, first: int, last: int) -> set[str]:
    start = plan_start(raw)
    return {s['id'] for s in raw['shifts'] if first <= week_of(s, start) < last}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--start', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--windows', required=True,
                        help='passes separated by ";", rounds by ",", windows solved together by "|", '
                             'e.g. 0-4|8-12,4-8|12-16;2-6|10-14 (windows of a round need disjoint horizons)')
    parser.add_argument('--context', type=int, default=2)
    parser.add_argument('--cands', type=int, default=4)
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--time', type=int, default=90)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--parallel', type=int, default=1, help='Hexaly instances at once (license tokens)')
    parser.add_argument('--subset', type=float, default=1.0,
                        help='share of staff free to move in candidates after the first (the rest pinned)')
    parser.add_argument('--focus', action='store_true',
                        help='every candidate frees the people over their weekly hours plus a --subset share')
    parser.add_argument('--full-score', action='store_true', help='score the full schedule after each pass')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    log_file = (args.out / 'path.log').open('a')
    t0 = time.monotonic()

    def log(message: str) -> None:
        line = f'[{time.monotonic() - t0:7.0f}s] {message}'
        print(line, flush=True)
        log_file.write(line + '\n')
        log_file.flush()

    raw = json.loads(args.input.read_text())
    incumbent = json.loads(args.start.read_text())
    for p, spec in enumerate(args.windows.split(';')):
        for item in spec.split(','):
            ranges = [tuple(int(x) for x in w.split('-')) for w in item.split('|')]
            log(f'pass {p} windows {item}')
            interiors = {r: interior_ids(raw, *r) for r in ranges}

            def solve_one(r: tuple[int, int]):
                unstable = set().union(*(ids for other, ids in interiors.items() if other != r))
                return do_window(raw, incumbent, r[0], r[1], args, args.out / f'pass{p}' / f'w{r[0]:02d}-{r[1]:02d}',
                                 log, unstable)

            with ThreadPoolExecutor(len(ranges)) as pool:
                results = list(pool.map(solve_one, ranges))
            for result in results:
                if result is not None:
                    incumbent = merge(incumbent, *result)
            (args.out / 'output.json').write_text(json.dumps(incumbent))
        if args.full_score:
            full = args.out / f'pass{p}_full_score.json'
            run_all([score_command(args.input, args.out / 'output.json', full, args.out / f'pass{p}_full_score.log')], 1)
            log(f'pass {p} full score: {json.loads(full.read_text()).get("feasible")} '
                + json.dumps({k: v for k, v in list(json.loads(full.read_text())['objective'].items())[:8]}))
    log(f'done in {time.monotonic() - t0:.0f}s')


if __name__ == '__main__':
    main()
