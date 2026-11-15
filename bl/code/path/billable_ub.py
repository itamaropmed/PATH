"""Upper bound on billable days: each patient's maximum billable days on its own (production's patient-week model,
ignoring every other patient), summed. Also reports which patients could reach more than the incumbent.

Usage: python -m path.billable_ub INPUT [SCHEDULE_JSON] [--procs 8]
"""

from __future__ import annotations

import argparse
import multiprocessing as mp

from ortools.sat.python import cp_model

import path.week_bound as wb
from path.core import load_instance
from path.week import patients, split_schedule, week_model

INST = None


def max_billable(patient):
    wm = week_model(INST, patient)
    m = cp_model.CpModel()
    m.Proto().copy_from(wm.proto)
    lits = [v for (p, _), v in wm.built.billable_literals.items() if p == patient]
    m.ClearObjective()
    m.Maximize(sum(lits))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 60
    status = solver.Solve(m)
    return patient, solver.StatusName(status), solver.ObjectiveValue(), solver.BestObjectiveBound(), len(lits)


def main():
    global INST
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule', nargs='?')
    ap.add_argument('--procs', type=int, default=8)
    a = ap.parse_args()
    INST = wb.INST = load_instance(a.input)
    inc = split_schedule(INST, wb.read_sessions(a.schedule), 'inc') if a.schedule else {}
    with mp.get_context('fork').Pool(a.procs) as pool:
        rows = pool.map(max_billable, patients(INST))
    ub = sum(r[3] for r in rows)
    print(f'separable upper bound on billable days: {ub:.0f} (sum of proven per-patient maxima; '
          f'{sum(r[1] != "OPTIMAL" for r in rows)} not proven)')
    if inc:
        print(f'incumbent billable days: {sum(c.billable_days for c in inc.values())}')
        short = [(p, inc[p].billable_days, int(b)) for p, _, _, b, _ in rows if p in inc and b > inc[p].billable_days + 1e-9]
        print(f'patients below their own maximum: {len(short)} (missing {sum(b - h for _, h, b in short)} days)')
        for p, h, b in short:
            print(f'  {p}: {h} of {b}')


if __name__ == '__main__':
    main()
