"""Upper bound on total billable days from the therapists whose daily individual capacity is a hard rule.

For every patient-day: (a) can it be billable on its own (patient-day sub-model, other patients ignored), and
(b) can it be billable without any capacity-ruled therapist. Days that pass (a) but fail (b) need at least one session
of a capacity-ruled therapist who can treat them. A small CP-SAT model then maximises billable days subject to: only
days passing (a); each such "needy" day matched to one of its capacity-ruled therapists within that therapist's daily
limit; each patient at most its own weekly maximum (production's patient-week model); and the capped total at least
the floor. Every step relaxes the production model, so the optimum is a valid upper bound (sub-problems not solved to
optimality are taken in the bound's favour).

Usage: python -m path.billable_cap_bound INPUT [--capped-floor 230] [--procs 16]
"""

from __future__ import annotations

import argparse
import multiprocessing as mp

from ortools.sat.python import cp_model

import path.week_bound as wb
from path.core import attendance, load_instance, sub_model
from path.week import patients, week_model

INST = None
CAPPED: set = set()


def _domain(proto, var_index):
    d = list(proto.variables[var_index].domain)
    return {v for lo, hi in zip(d[::2], d[1::2]) for v in range(lo, hi + 1)}


def classify(key):
    sm = sub_model(INST, key)
    lit = sm.built.billable_literals.get(key)
    if lit is None:
        return key, False, False, ()
    eligible = set()
    for cid, sv in sm.built.session_vars.items():
        if sv.provider is not None:
            eligible |= _domain(sm.proto, sv.provider.Index()) & CAPPED
        for pid, att in attendance(sv).items():
            idx = INST.sched.providers[pid].index if pid in INST.sched.providers else None
            if idx in CAPPED:
                eligible.add(idx)

    def can_bill(block):
        m = cp_model.CpModel()
        m.Proto().copy_from(sm.proto)
        if block:
            for cid, sv in sm.built.session_vars.items():
                if sv.provider is not None:
                    for idx in _domain(sm.proto, sv.provider.Index()) & CAPPED:
                        m.Add(sv.provider != idx).OnlyEnforceIf(sv.present)
                for pid, att in attendance(sv).items():
                    if pid in INST.sched.providers and INST.sched.providers[pid].index in CAPPED:
                        m.Add(att == 0)
        m.ClearObjective()
        m.Add(lit == 1)
        s = cp_model.CpSolver()
        s.parameters.num_search_workers = 1
        s.parameters.max_time_in_seconds = 60
        st = s.Solve(m)
        if st == cp_model.INFEASIBLE:
            return False
        return True

    alone = can_bill(False)
    needy = alone and bool(eligible) and not can_bill(True)
    return key, alone, needy, tuple(sorted(eligible))


def own_max(patient):
    wm = week_model(INST, patient)
    m = cp_model.CpModel()
    m.Proto().copy_from(wm.proto)
    lits = [v for (p, _), v in wm.built.billable_literals.items() if p == patient]
    m.ClearObjective()
    m.Maximize(sum(lits))
    s = cp_model.CpSolver()
    s.parameters.num_search_workers = 1
    s.parameters.max_time_in_seconds = 60
    s.Solve(m)
    return patient, int(s.BestObjectiveBound() + 1e-6)


def main():
    global INST, CAPPED
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('--capped-floor', type=int, default=230)
    ap.add_argument('--procs', type=int, default=16)
    a = ap.parse_args()
    INST = wb.INST = load_instance(a.input)
    caps = wb.capacity_limits(INST)
    CAPPED = {i for i, _ in caps}
    with mp.get_context('fork').Pool(a.procs) as pool:
        rows = pool.map(classify, sorted(INST.by_pd))
        maxima = dict(pool.map(own_max, patients(INST)))
    alone = {k for k, ok, _, _ in rows if ok}
    needy = {k: e for k, ok, nd, e in rows if nd}
    print(f'patient-days: {len(rows)}; can be billable alone: {len(alone)}; need a capacity-ruled therapist: {len(needy)}; '
          f'capacity-ruled slots: {sum(caps.values())}; per-patient maxima sum: {sum(maxima.values())}', flush=True)

    from rehabilitation_allocation.rehab_cpsat.model.scheduling import exceedable_day_caps
    weekly_caps = exceedable_day_caps(INST.sched) if INST.sched.allow_days_over_cap else {}
    m = cp_model.CpModel()
    b = {k: m.NewBoolVar(f'b{k}') for k in alone}
    use = {}
    for k, eligible in needy.items():
        ys = []
        for t in eligible:
            if (t, k[1]) in caps:
                y = m.NewBoolVar('')
                use.setdefault((t, k[1]), []).append(y)
                ys.append(y)
        m.Add(sum(ys) >= b[k])
    for td, ys in use.items():
        m.Add(sum(ys) <= caps[td])
    by_p = {}
    for k, v in b.items():
        by_p.setdefault(k[0], []).append(v)
    counted = []
    for p, vs in by_p.items():
        m.Add(sum(vs) <= maxima.get(p, len(vs)))
        cap = weekly_caps.get(p)
        if cap is not None:
            c = m.NewIntVar(0, min(cap, len(vs)), '')
            m.Add(c <= sum(vs))
            counted.append(c)
    if counted:
        m.Add(sum(counted) >= a.capped_floor)
    m.Maximize(sum(b.values()))
    s = cp_model.CpSolver()
    s.parameters.num_search_workers = a.procs
    s.parameters.max_time_in_seconds = 600
    st = s.Solve(m)
    print(f'bound model: {s.StatusName(st)}; value {s.ObjectiveValue():.0f}; upper bound {s.BestObjectiveBound():.0f}', flush=True)


if __name__ == '__main__':
    main()
