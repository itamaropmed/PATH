"""Is 226 billable days possible? Every patient would need its own maximum (the separable bound is 226), so add
billable_p == max_p for every patient to production's full model and ask CP-SAT for any feasible schedule.
INFEASIBLE proves 225 is the most billable days any schedule can have.

Usage: python -m path.billable_226 INPUT [--seconds 1800] [--workers 48]
"""

from __future__ import annotations

import argparse
import multiprocessing as mp

from ortools.sat.python import cp_model

import path.billable_ub as bu
import path.week_bound as wb
from path.core import load_instance
from path.prod import full_model
from path.week import patients


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('--seconds', type=float, default=1800)
    ap.add_argument('--workers', type=int, default=48)
    ap.add_argument('--hint', default=None, help='schedule.json to hint (e.g. the best known schedule)')
    ap.add_argument('--out', default=None, help='write the found schedule here')
    a = ap.parse_args()
    inst = bu.INST = wb.INST = load_instance(a.input)
    with mp.get_context('fork').Pool(16) as pool:
        rows = pool.map(bu.max_billable, patients(inst))
    maxima = {p: int(round(b)) for p, _, _, b, _ in rows}
    print(f'separable bound {sum(maxima.values())}', flush=True)
    fm = full_model(inst)
    m = fm.built.model
    by_patient = {}
    for (p, _d), lit in fm.built.billable_literals.items():
        by_patient.setdefault(p, []).append(lit)
    for p, lits in by_patient.items():
        m.Add(sum(lits) >= maxima.get(p, 0))
    m.ClearObjective()
    if a.hint:
        from path.lns import read_vals
        vals = read_vals(a.hint)
        for cid, idx in fm.var_index.items():
            v = vals.get(cid)
            m.AddHint(m.GetBoolVarFromProtoIndex(idx['present']), 1 if v else 0)
            if v is not None:
                m.AddHint(m.GetIntVarFromProtoIndex(idx['start']), v[0])
                m.AddHint(m.GetIntVarFromProtoIndex(idx['duration']), v[1])
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = a.workers
    solver.parameters.max_time_in_seconds = a.seconds
    solver.parameters.max_memory_in_mb = 400_000
    solver.parameters.log_search_progress = True
    solver.parameters.log_to_stdout = True
    status = solver.Solve(m)
    print(f'RESULT: {solver.StatusName(status)} after {solver.WallTime():.0f}s', flush=True)
    if a.out and status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        import json
        pname = {info.index: pid for pid, info in inst.sched.providers.items()}
        rows = []
        for cid, idx in fm.var_index.items():
            if not solver.Value(m.GetBoolVarFromProtoIndex(idx['present'])):
                continue
            prov = pname[solver.Value(m.GetIntVarFromProtoIndex(idx['provider']))] if 'provider' in idx else None
            att = sorted(pid for pid, ai in idx['attend'].items() if solver.Value(m.GetBoolVarFromProtoIndex(ai)))
            rows.append({'cand_id': cid, 'start': solver.Value(m.GetIntVarFromProtoIndex(idx['start'])),
                         'duration': solver.Value(m.GetIntVarFromProtoIndex(idx['duration'])), 'provider': prov,
                         'attendees': att})
        json.dump(rows, open(a.out, 'w'))
        print(f'saved {len(rows)} sessions to {a.out}', flush=True)


if __name__ == '__main__':
    main()
