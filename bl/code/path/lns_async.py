"""Asynchronous PATH-LNS for Beit Loewenstein: every worker always holds a neighbourhood of the latest incumbent.

A worker frees a set of patient-days of the incumbent it was given and re-solves them in production's full model
(path.lns.solve). When it returns, its new patient-days are grafted onto the CURRENT incumbent (which may have moved
since), the touched patients' weeks are re-scored exactly by production's patient-week model (path.week), and the
graft is kept if the rows that couple patients still hold (path.coupling) and it improves the incumbent. So
improvements found in parallel combine instead of all but one being thrown away. Every accepted incumbent is
re-checked in the full model once a minute.

Phases, as production's own lexicographic order: maximise billable days first (until --billable-seconds or
--billable-stall seconds without gain), then production's weighted objective with billable days held.

Usage: python -m path.lns_async INPUT SCHEDULE_JSON|none OUT_DIR [--seconds 7200] [--procs 60] ...
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import queue
import random
import time
from collections import Counter, deque

from path.core import Session
from path.coupling import Coupling
from path.lns import Neighbourhoods, W, init_worker, read_vals, solve, write_schedule
from path.week import group_constant, make_column, patients


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule')
    ap.add_argument('out')
    ap.add_argument('--seconds', type=float, default=7200)
    ap.add_argument('--procs', type=int, default=60)
    ap.add_argument('--step-seconds', type=float, default=15)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--scale', type=float, default=2.0)
    ap.add_argument('--init-seconds', type=float, default=120)
    ap.add_argument('--init-workers', type=int, default=32)
    ap.add_argument('--billable-seconds', type=float, default=900)
    ap.add_argument('--billable-stall', type=float, default=120, help='seconds without a billable gain ending phase 1')
    ap.add_argument('--max-grow', type=float, default=4.0)
    ap.add_argument('--workers', type=int, default=1, help='CP-SAT workers per neighbourhood solve')
    a = ap.parse_args()
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.monotonic()
    log = open(os.path.join(a.out, 'progress.log'), 'a')

    def say(msg):
        line = f'{time.monotonic() - t0:8.1f}s {msg}'
        print(line, flush=True)
        log.write(line + '\n')
        log.flush()

    say(f'config {vars(a)}')
    init_worker(a.input)
    inst = W['inst']
    gc = group_constant(inst)
    coupling = Coupling(inst)
    rng = random.Random(a.seed)
    hoods = Neighbourhoods(inst, rng)
    base_size = dict(hoods.size)
    if a.schedule == 'none':
        W['workers'] = a.init_workers
        budget, r = a.init_seconds, None
        while r is None:
            r = solve(({}, frozenset(inst.by_pd), (0, {}), budget, a.seed, 'billable' if a.billable_seconds > 0 else 'weighted'))
            if r is None:
                say(f'no schedule found in {budget:.0f}s; retrying with {2 * budget:.0f}s')
                budget *= 2
        W['workers'] = 1
        vals = r[1]
        say(f'initial full solve ({budget:.0f}s): billable {r[2]}')
    else:
        vals = read_vals(a.schedule)

    def week_of(p, v):
        return make_column(inst, p, [Session(cid, *x) for cid, x in v.items() if inst.cands[cid].patient_id == p], 'lns')

    cols = {p: week_of(p, vals) for p in patients(inst)}
    tier: dict = {}

    def score_of(cs, mode):
        if mode == 'billable':
            return -sum(c.billable_days for c in cs.values())
        return sum(c.cost for c in cs.values()) - gc

    mode = 'billable' if a.billable_seconds > 0 else 'weighted'
    phase_start = last_gain = time.monotonic()
    current = score_of(cols, mode)
    say(f'start [{mode}]: objective {score_of(cols, "weighted")}, billable {-score_of(cols, "billable")}')

    results: queue.Queue = queue.Queue()
    pool = mp.get_context('fork').Pool(a.procs, initializer=init_worker, initargs=(a.input, a.workers))
    in_flight = 0
    grow = 1.0
    recent: deque = deque(maxlen=a.procs)
    stats = Counter()
    accepted = 0
    last_check = time.monotonic()
    trace = []

    def submit():
        nonlocal in_flight
        hoods.size = {k: max(1, int(round(v * a.scale * grow))) for k, v in base_size.items()}
        costs = {p: c.cost for p, c in cols.items()}
        kind, free = hoods.pick(costs)
        floors = (sum(c.billable_days for c in cols.values()), tier)
        job = (dict(vals), free, floors, a.step_seconds, rng.randrange(1 << 30), mode)
        base = (current, floors[0])
        pool.apply_async(solve, (job,), callback=lambda r, k=kind, f=free, m=mode, b=base: results.put((k, f, m, b, r)),
                         error_callback=lambda e, k=kind, f=free, m=mode, b=base: results.put((k, f, m, b, None)))
        in_flight += 1

    while time.monotonic() - t0 < a.seconds:
        if mode == 'billable' and (time.monotonic() - phase_start > a.billable_seconds
                                   or time.monotonic() - last_gain > a.billable_stall):
            mode = 'weighted'
            current = score_of(cols, mode)
            grow = 1.0
            last_gain = time.monotonic()
            say(f'billable phase done: billable {sum(c.billable_days for c in cols.values())}; objective {current}')
        while in_flight < a.procs:
            submit()
        kind, free, job_mode, base, r = results.get()
        in_flight -= 1
        gain = 0.0
        own_gain = r is not None and ((r[2] > base[1]) if job_mode == 'billable' else (r[0] < base[0] - 1e-6))
        if own_gain and job_mode == mode:
            touched = {p for p, _ in free}
            new_vals = {cid: v for cid, v in vals.items() if (inst.cands[cid].patient_id, inst.cands[cid].day) not in free}
            new_vals.update({cid: v for cid, v in r[1].items() if (inst.cands[cid].patient_id, inst.cands[cid].day) in free})
            new_cols = dict(cols)
            ok = True
            for p in touched:
                col = week_of(p, new_vals)
                if col is None:
                    ok = False
                    break
                new_cols[p] = col
            if ok and sum(c.billable_days for c in new_cols.values()) >= sum(c.billable_days for c in cols.values()):
                score = score_of(new_cols, mode)
                bad = coupling.violations(new_cols.values()) if score < current - 1e-6 else []
                if bad:
                    stats[('reject', bad[0].split(' ')[0], False)] += 1
                    if stats[('reject', 'logged', False)] < 5:
                        stats[('reject', 'logged', False)] += 1
                        say(f'graft rejected ({len(bad)}): {bad[:3]}')
                elif score >= current - 1e-6:
                    stats[('stale', kind, False)] += 1
                if score < current - 1e-6 and not bad:
                    gain = current - score
                    vals, cols, current = new_vals, new_cols, score
                    accepted += 1
                    if mode == 'billable':
                        last_gain = time.monotonic()
                    obj = score_of(cols, 'weighted')
                    bill = -score_of(cols, 'billable')
                    trace.append((time.monotonic() - t0, obj, bill))
                    write_schedule(vals, os.path.join(a.out, 'schedule.json'))
                    say(f'[{mode}] objective {obj}, billable {bill}  ({kind}, -{gain:.0f}; size x{grow:.2f})')
        hoods.reward(kind, gain)
        stats[(job_mode, kind, gain > 0)] += 1
        recent.append(bool(own_gain))
        if len(recent) == recent.maxlen:
            rate = sum(recent) / len(recent)
            grow = min(grow * 1.1, a.max_grow) if rate < 0.05 else max(grow / 1.05, 0.5) if rate > 0.4 else grow
        if time.monotonic() - last_check > 60:
            last_check = time.monotonic()
            check = solve((vals, frozenset(), (0, {}), 120, 0))
            obj = score_of(cols, 'weighted')
            if check is None or abs(check[0] - obj) > 1e-6:
                say(f'FULL-MODEL CHECK FAILED: full {check and check[0]} vs columns {obj}')
                raise SystemExit(1)
    pool.terminate()
    obj = score_of(cols, 'weighted')
    json.dump({'objective': obj, 'billable': -score_of(cols, 'billable'), 'accepted': accepted,
               'elapsed': time.monotonic() - t0, 'trace': trace,
               'stats': {f'{m}:{k}:{ok}': n for (m, k, ok), n in stats.items()}},
              open(os.path.join(a.out, 'result.json'), 'w'), indent=1)
    say(f'done: objective {obj}, billable {-score_of(cols, "billable")}, accepted {accepted}')


if __name__ == '__main__':
    main()
