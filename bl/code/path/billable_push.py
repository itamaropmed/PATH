"""Find a 226-billable-day schedule from a 225 one: free the short patient's week plus random patient-days that
share therapists with it, and re-solve production's full model for billable days with the floor held.

Usage: python -m path.billable_push INPUT SCHEDULE_JSON OUT_JSON --patient P0061 [--procs 30] [--seconds 3600]
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import random
import time

from path.lns import W, init_worker, read_vals, solve, write_schedule


def attempt(args):
    vals, free, floor, seconds, seed = args
    r = solve((vals, free, (floor, {}), seconds, seed, 'billable'))
    return None if r is None else (r[2], r[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule')
    ap.add_argument('out')
    ap.add_argument('--patient', required=True)
    ap.add_argument('--procs', type=int, default=30)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--step-seconds', type=float, default=60)
    ap.add_argument('--seconds', type=float, default=3600)
    a = ap.parse_args()
    t0 = time.monotonic()
    init_worker(a.input)
    inst = W['inst']
    vals = read_vals(a.schedule)
    base = solve((vals, frozenset(), (0, {}), 120, 0, 'billable'))
    floor = base[2]
    print(f'start: billable {floor}', flush=True)
    target_keys = [k for k in inst.by_pd if k[0] == a.patient]
    shared = set()
    providers = {pid for k in target_keys for c in inst.by_pd[k] for pid in (*c.eligible_provider_ids, *c.mandatory_provider_ids)}
    for k, cs in inst.by_pd.items():
        if k[0] != a.patient and any(pid in providers for c in cs for pid in (*c.eligible_provider_ids, *c.mandatory_provider_ids)):
            shared.add(k)
    shared = sorted(shared)
    print(f'{len(target_keys)} target patient-days, {len(shared)} sharing therapists', flush=True)
    rng = random.Random(0)
    pool = mp.get_context('fork').Pool(a.procs, initializer=init_worker, initargs=(a.input, a.workers))
    tries = 0
    while time.monotonic() - t0 < a.seconds:
        jobs = []
        for _ in range(a.procs):
            n = rng.choice((15, 25, 40, 60))
            free = frozenset(target_keys) | frozenset(rng.sample(shared, min(n, len(shared))))
            jobs.append((vals, free, floor, a.step_seconds, rng.randrange(1 << 30)))
        for res in pool.imap_unordered(attempt, jobs):
            tries += 1
            if res is not None and res[0] > floor:
                write_schedule(res[1], a.out)
                print(f'FOUND billable {res[0]} after {tries} tries, {time.monotonic() - t0:.0f}s -> {a.out}', flush=True)
                pool.terminate()
                return
        print(f'{time.monotonic() - t0:.0f}s: {tries} tries, still {floor}', flush=True)
    pool.terminate()
    print('not found', flush=True)


if __name__ == '__main__':
    main()
