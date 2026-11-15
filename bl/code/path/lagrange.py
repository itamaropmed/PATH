"""Lagrangian lower bound for a Beit Loewenstein week, by subgradient ascent over the patient-week relaxation.

Relax every row that couples patients (therapist time, equipment, therapist load and day caps, group seats and
instances, the lexicographic locks). For multipliers pi (>= 0 on <= rows, <= 0 on >= rows):
    L(pi) = sum_p min over p's weeks (cost + pi . usage)  +  sum_g min over y_g of (pi . usage of y_g) y_g  -  pi . rhs
is a lower bound on production's objective + group constant, for every pi. Each patient's minimum is solved by CP-SAT
on production's patient-week model (path.week_bound.Pricing); its proven lower bound keeps L valid when a pricing
solve is cut off. Multipliers move along the subgradient with a Polyak step towards the incumbent.

Usage: python -m path.lagrange INPUT SCHEDULE_JSON OUT_DIR [--iters 400] [--procs 64] [--no-locks]
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import pickle
import time
from collections import defaultdict

import path.week_bound as wb
from path.core import load_instance
from path.week import group_constant, make_column, patients, split_schedule


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule')
    ap.add_argument('out')
    ap.add_argument('--iters', type=int, default=400)
    ap.add_argument('--seconds', type=float, default=7200)
    ap.add_argument('--procs', type=int, default=64)
    ap.add_argument('--price-seconds', type=float, default=20)
    ap.add_argument('--theta', type=float, default=1.0)
    ap.add_argument('--no-locks', action='store_true')
    a = ap.parse_args()
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.monotonic()
    tag = 'lagrange_nolocks' if a.no_locks else 'lagrange'
    log = open(os.path.join(a.out, f'{tag}.log'), 'a')

    def say(msg):
        line = f'{time.monotonic() - t0:8.1f}s {msg}'
        print(line, flush=True)
        log.write(line + '\n')
        log.flush()

    inst = wb.INST = load_instance(a.input)
    gc = group_constant(inst)
    incumbent = split_schedule(inst, wb.read_sessions(a.schedule), 'incumbent')
    upper = sum(c.cost for c in incumbent.values())
    say(f'incumbent {upper - gc}, group constant {gc}, locks={not a.no_locks}')

    rows = wb.MasterLP(inst, incumbent, locks=not a.no_locks)
    for p in patients(inst):
        rows.add(make_column(inst, p, (), 'empty'))
    for col in incumbent.values():
        rows.add(col)
    _, lp_duals = rows.solve()
    # GLOP's duals of the maximisation of -cost are the same multipliers for the minimisation of cost
    pi = {k: v for k, v in lp_duals.items() if k[0] != 'conv' and abs(v) > 1e-9}

    def rhs(key):
        r = rows.rows.get(key)
        if r is None:
            r = rows.makers[key[0]](*key[1:]) if key[0] in rows.makers else None
        return r

    def project(key, value):
        r = rhs(key)
        if r is None:
            return 0.0
        lo, hi = r.lb(), r.ub()
        if lo <= -1e20:
            return max(0.0, value)
        if hi >= 1e20:
            return min(0.0, value)
        return value

    procs = mp.get_context('fork').Pool(a.procs)
    best, best_pi = -math.inf, dict(pi)
    theta, since = a.theta, 0
    history = []
    pool = {}
    for it in range(a.iters):
        jobs = [(p, pi, a.price_seconds, it) for p in patients(inst)]
        lbs, cols, unfinished = {}, {}, 0
        for patient, lb, col, status in procs.imap_unordered(wb.price, jobs, chunksize=1):
            lbs[patient] = lb
            unfinished += status != 'OPTIMAL'
            if col is not None:
                cols[patient] = col
                pool.setdefault(col.signature, col)
        value = sum(lbs.values())
        usage = defaultdict(float)
        for col in cols.values():
            for key, coef in wb.column_rows(inst, col):
                usage[key] += coef
        for gid, y in rows.y.items():
            red = sum(pi.get(k, 0.0) * c for k, c in rows.y_rows[gid])
            yv = y.lb() if red > 0 else y.ub()
            value += red * yv
            for k, c in rows.y_rows[gid]:
                usage[k] += c * yv
        keys = set(usage) | set(pi)
        grad = {}
        for key in keys:
            r = rhs(key)
            if r is None:
                continue
            lo, hi = r.lb(), r.ub()
            b = hi if hi < 1e20 and (pi.get(key, 0.0) >= 0 or lo <= -1e20) else lo
            value -= pi.get(key, 0.0) * b
            g = usage.get(key, 0.0) - b
            if hi < 1e20 and lo > -1e20 and lo == hi:
                grad[key] = g
            elif hi < 1e20 and lo <= -1e20:
                grad[key] = g if (g > 0 or pi.get(key, 0.0) > 0) else 0.0
            else:
                g = usage.get(key, 0.0) - lo
                grad[key] = g if (g < 0 or pi.get(key, 0.0) < 0) else 0.0
        bound = value - gc
        if bound > best + 1e-6:
            best, best_pi, since = bound, dict(pi), 0
        else:
            since += 1
            if since >= 8:
                theta, since, pi = theta / 2, 0, dict(best_pi)
        norm = sum(g * g for g in grad.values())
        if norm < 1e-9:
            say(f'iter {it}: zero subgradient, bound {bound:.2f} is the Lagrangian optimum')
            break
        step = theta * max(upper - value, 1.0) / norm
        pi = {k: project(k, pi.get(k, 0.0) + step * grad.get(k, 0.0)) for k in keys}
        pi = {k: v for k, v in pi.items() if abs(v) > 1e-9}
        history.append({'iter': it, 't': time.monotonic() - t0, 'lagrangian': bound, 'bound': best, 'theta': theta,
                        'unfinished': unfinished, 'violated': sum(1 for g in grad.values() if g > 0)})
        say(f'iter {it}: L {bound:.2f}  best {best:.2f}  theta {theta:.4f}  violated rows '
            f'{sum(1 for g in grad.values() if g > 0)}  unfinished pricing {unfinished}  pool {len(pool)}')
        json.dump({'incumbent': upper - gc, 'bound': best, 'bound_int': math.ceil(best - 1e-6),
                   'gap': (upper - gc - best) / (upper - gc), 'locks': not a.no_locks, 'history': history},
                  open(os.path.join(a.out, f'{tag}.json'), 'w'), indent=1)
        if it % 10 == 9:
            pickle.dump({'pool': list(pool.values()), 'pi': best_pi}, open(os.path.join(a.out, f'{tag}_pool.pkl'), 'wb'))
        if time.monotonic() - t0 > a.seconds or theta < 1e-4:
            break
    procs.terminate()
    pickle.dump({'pool': list(pool.values()), 'pi': best_pi}, open(os.path.join(a.out, f'{tag}_pool.pkl'), 'wb'))
    say(f'done: bound {best:.2f} (incumbent {upper - gc}, gap {(upper - gc - best) / (upper - gc):.2%})')


if __name__ == '__main__':
    main()
