"""Push total billable days on the whole production model from a schedule, holding its capped days, and report the
best total and CP-SAT's proven upper bound on it.

Usage: python -m path.billable_max INPUT SCHEDULE_JSON OUT_JSON [--seconds S] [--workers W]
"""

from __future__ import annotations

import argparse

from path import lns
from path.lns import W, read_vals, solve, write_schedule


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule')
    ap.add_argument('out')
    ap.add_argument('--seconds', type=float, default=3600)
    ap.add_argument('--workers', type=int, default=16)
    a = ap.parse_args()
    lns.init_worker(a.input, a.workers)
    vals = read_vals(a.schedule)
    by_patient = {}
    for cid, _ in vals.items():
        by_patient.setdefault(W['inst'].cands[cid].patient_id, set()).add(W['inst'].cands[cid].day)
    r0 = solve((vals, frozenset(), (0, {}, 0), 120, 0, 'weighted'))
    total0 = r0[2]
    from path.lns import capped_days
    from path.week import make_column, patients
    from path.core import Session
    inst = W['inst']
    cols = {p: make_column(inst, p, [Session(c, *v) for c, v in vals.items() if inst.cands[c].patient_id == p], 'x')
            for p in patients(inst)}
    capped0 = capped_days({p: c.billable_days for p, c in cols.items()})
    print(f'start: billable {total0}, capped {capped0}', flush=True)
    r = solve((vals, frozenset(inst.by_pd), (total0, {}, capped0), a.seconds, 1, 'global_billable'))
    scale = len(W['lits']) + 1
    bound = -W['last_bound']
    print(f'status {W["last_status"]}; lexicographic bound {bound:.0f} -> capped <= {bound // scale:.0f}, '
          f'total <= {bound - scale * (bound // scale):.0f} at that capped', flush=True)
    if r is not None:
        write_schedule(r[1], a.out)
        print(f'best: billable {r[2]}', flush=True)


if __name__ == '__main__':
    main()
