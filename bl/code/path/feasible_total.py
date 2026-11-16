"""Is a total of N billable days (capped days at least the floor) feasible in the full production model?
Finds such a schedule or proves there is none. Usage: python -m path.feasible_total INPUT HINT_JSON OUT_JSON N
[--capped-floor 230] [--seconds S] [--workers W]"""
import argparse
from path import lns
from path.lns import W, read_vals, solve, write_schedule

ap = argparse.ArgumentParser()
ap.add_argument('input'); ap.add_argument('hint'); ap.add_argument('out'); ap.add_argument('total', type=int)
ap.add_argument('--capped-floor', type=int, default=230)
ap.add_argument('--seconds', type=float, default=7200)
ap.add_argument('--workers', type=int, default=16)
a = ap.parse_args()
lns.init_worker(a.input, a.workers)
r = solve((read_vals(a.hint), frozenset(W['inst'].by_pd), (a.total, {}, a.capped_floor), a.seconds, 1, 'global_billable'))
print(f'total >= {a.total}, capped >= {a.capped_floor}: {W["last_status"]}', flush=True)
if r is not None:
    write_schedule(r[1], a.out)
    print(f'found: billable {r[2]}', flush=True)
