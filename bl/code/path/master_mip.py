"""PATH master for Beit Loewenstein: choose one patient-week column per patient from a pool, by CP-SAT.

Rows are those of path.week_bound.MasterLP (therapist time, equipment, therapist load and day caps, group seats and
instances, optional lexicographic floors); every column is a week production's own patient-week model accepts, so a
master solution is a full schedule production accepts (checked again in the full model by path.lns.solve).

Usage: python -m path.master_mip INPUT OUT_DIR --pools a.pkl b.pkl --schedules s1.json s2.json
       [--seconds 600] [--workers 32] [--billable-floor N]
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import time
from collections import defaultdict

from ortools.sat.python import cp_model

import path.week_bound as wb
from path.core import load_instance
from path.week import group_constant, make_column, patients, split_schedule


def solve_master(inst, columns: list, seconds: float, workers: int, billable_floor: int | None = None,
                 hint: dict | None = None, log_progress: bool = False):
    sched = inst.sched
    rows = wb.MasterLP(inst, {}, locks=False)
    by_patient = defaultdict(list)
    seen = set()
    for col in columns:
        if col is None or col.signature in seen:
            continue
        seen.add(col.signature)
        by_patient[col.patient].append(col)
    m = cp_model.CpModel()
    terms = defaultdict(list)
    xs = {}
    for p in patients(inst):
        options = by_patient.get(p, [])
        if not options:
            raise ValueError(f'no column for patient {p}')
        vs = []
        for j, col in enumerate(options):
            x = m.NewBoolVar(f'x_{p}_{j}')
            vs.append((x, col))
            for key, a in wb.column_rows(inst, col):
                terms[key].append((int(round(a)), x))
        m.AddExactlyOne([x for x, _ in vs])
        xs[p] = vs
    ys = {}
    for gid, y_lp in rows.y.items():
        y = m.NewBoolVar(f'y_{gid}')
        if y_lp.lb() >= 1:
            m.Add(y == 1)
        ys[gid] = y
        for key, a in rows.y_rows[gid]:
            if key[0] == 'gtier':
                continue
            terms[key].append((int(round(a)), y))
    for key, ts in terms.items():
        if key[0] in ('tier', 'bill', 'gtier'):
            continue
        r = rows.rows.get(key)
        if r is None and key[0] in rows.makers:
            r = rows.makers[key[0]](*key[1:])
        if r is None:
            continue
        lo, hi = r.lb(), r.ub()
        expr = sum(a * v for a, v in ts)
        if hi < 1e20:
            m.Add(expr <= int(round(hi)))
        if lo > -1e20:
            m.Add(expr >= int(round(lo)))
    if billable_floor is not None:
        m.Add(sum(col.billable_days * x for vs in xs.values() for x, col in vs) >= billable_floor)
    m.Minimize(sum(int(round(col.cost)) * x for vs in xs.values() for x, col in vs))
    if hint:
        for p, vs in xs.items():
            want = hint.get(p)
            for x, col in vs:
                m.AddHint(x, 1 if want is not None and col.signature == want.signature else 0)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = workers
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.log_search_progress = log_progress
    status = solver.Solve(m)
    info = {'status': solver.StatusName(status), 'columns': sum(len(v) for v in xs.values()), 'wall': solver.WallTime()}
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, info
    chosen = {p: next(col for x, col in vs if solver.Value(x)) for p, vs in xs.items()}
    gc = group_constant(inst)
    info['objective'] = solver.ObjectiveValue() - gc
    info['bound'] = solver.BestObjectiveBound() - gc
    info['billable'] = sum(c.billable_days for c in chosen.values())
    return chosen, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('out')
    ap.add_argument('--pools', nargs='*', default=[])
    ap.add_argument('--schedules', nargs='*', default=[])
    ap.add_argument('--seconds', type=float, default=600)
    ap.add_argument('--workers', type=int, default=32)
    ap.add_argument('--billable-floor', type=int, default=None)
    a = ap.parse_args()
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.monotonic()
    inst = wb.INST = load_instance(a.input)
    columns = [make_column(inst, p, (), 'empty') for p in patients(inst)]
    hint = None
    for path in a.schedules:
        split = split_schedule(inst, wb.read_sessions(path), os.path.basename(os.path.dirname(path)))
        columns += list(split.values())
        hint = hint or split
    for path in a.pools:
        data = pickle.load(open(path, 'rb'))
        columns += data['pool'] if isinstance(data, dict) else data
    chosen, info = solve_master(inst, columns, a.seconds, a.workers, a.billable_floor, hint, log_progress=False)
    info['elapsed'] = time.monotonic() - t0
    print(json.dumps(info), flush=True)
    if chosen is not None:
        rows = [{'cand_id': s.cand_id, 'start': s.start, 'duration': s.duration, 'provider': s.provider,
                 'attendees': list(s.attendees)} for c in chosen.values() for s in c.sessions]
        json.dump(rows, open(os.path.join(a.out, 'schedule.json'), 'w'))
    json.dump(info, open(os.path.join(a.out, 'master.json'), 'w'), indent=1)


if __name__ == '__main__':
    main()
