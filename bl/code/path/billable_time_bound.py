"""Upper bound on total billable days from a time-aggregated relaxation of the production model.

Every candidate session may be chosen, at its shortest duration, with one eligible therapist (all mandatory therapists
for joint and group sessions). Per therapist-day the chosen minutes fit in the therapist's available time, and the hard
per-day session caps hold; per patient-day the chosen minutes fit in the patient's window. A patient-day is billable when
its billable contributions reach the threshold (joint sessions counted per discipline, an upper bound). The capped total
is held at the floor. Weekly demand targets and per-day demand caps hold; exact timing, gaps and group seat limits are dropped, so the optimum is an
upper bound on production's total billable days.

Usage: python -m path.billable_time_bound INPUT [--capped-floor 230] [--seconds 1800] [--workers 16]
"""

from __future__ import annotations

import argparse
from collections import defaultdict

from ortools.sat.python import cp_model

import path.week_bound as wb
from path.core import load_instance

DAY_STEPS = 96


def overlap(windows, lo, hi):
    return sum(max(0, min(b, hi) - max(a, lo)) for a, b in windows)


def mip_bound(m: cp_model.CpModel, a) -> None:
    """Re-solve the same model (all linear) with a MIP solver as an independent check, and report its LP bound."""
    from ortools.linear_solver import pywraplp
    proto = m.Proto()
    for name in ('SCIP', 'CBC'):
        lp = pywraplp.Solver.CreateSolver(name)
        if lp is not None:
            break
    xs = []
    for v in proto.variables:
        dom = list(v.domain)
        lo, hi = dom[0], dom[-1]
        xs.append(lp.IntVar(lo, hi, '') if a.mip == 'mip' else lp.NumVar(lo, hi, ''))
    for ct in proto.constraints:
        lin = ct.linear
        if len(ct.enforcement_literal) or len(lin.vars) == 0:
            raise RuntimeError('non-linear constraint in the bound model')
        dom = list(lin.domain)
        lo, hi = dom[0], dom[-1]
        r = lp.Constraint(max(lo, -lp.infinity()) if lo > -2**62 else -lp.infinity(), hi if hi < 2**62 else lp.infinity())
        for i, c in zip(lin.vars, lin.coeffs):
            r.SetCoefficient(xs[i], c)
    obj = lp.Objective()
    for i, c in zip(proto.objective.vars, proto.objective.coeffs):
        obj.SetCoefficient(xs[i], c)
    if proto.objective.scaling_factor < 0:
        obj.SetMinimization()
        sign = -1
    else:
        obj.SetMinimization()
        sign = 1
    lp.SetTimeLimit(int(a.seconds * 1000))
    st = lp.Solve()
    val = sign * proto.objective.scaling_factor * obj.Value() if proto.objective.scaling_factor else obj.Value()
    bnd = sign * proto.objective.scaling_factor * obj.BestBound() if proto.objective.scaling_factor else obj.BestBound()
    print(f'{a.mip} ({name}): status {st}; value {val:.2f}; bound {bnd:.2f}', flush=True)


def export_certificate(m: cp_model.CpModel, path: str) -> None:
    """Write the bound model as plain linear rows plus GLOP's LP duals, for a solver-free check (certificate_check.py)."""
    import json
    from ortools.linear_solver import pywraplp
    proto = m.Proto()
    lp = pywraplp.Solver.CreateSolver('GLOP')
    xs = []
    bounds = []
    for v in proto.variables:
        dom = list(v.domain)
        xs.append(lp.NumVar(dom[0], dom[-1], ''))
        bounds.append([dom[0], dom[-1]])
    rows, cons = [], []
    big = 2 ** 62
    for ct in proto.constraints:
        lin = ct.linear
        dom = list(lin.domain)
        lo = dom[0] if dom[0] > -big else None
        hi = dom[-1] if dom[-1] < big else None
        r = lp.Constraint(lo if lo is not None else -lp.infinity(), hi if hi is not None else lp.infinity())
        coeffs = list(zip(list(lin.vars), list(lin.coeffs)))
        for i, c in coeffs:
            r.SetCoefficient(xs[i], c)
        rows.append({'lo': lo, 'hi': hi, 'coeffs': coeffs})
        cons.append(r)
    obj = lp.Objective()
    objective = {i: -c for i, c in zip(proto.objective.vars, proto.objective.coeffs)}
    for i, c in objective.items():
        obj.SetCoefficient(xs[i], c)
    obj.SetMaximization()
    st = lp.Solve()
    duals = [r.dual_value() for r in cons]
    print(f'LP status {st}; LP max {obj.Value():.4f}', flush=True)
    json.dump({'bounds': bounds, 'rows': rows, 'objective': list(objective.items()), 'duals': duals,
               'lp_value': obj.Value()}, open(path, 'w'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('--capped-floor', type=int, default=230)
    ap.add_argument('--seconds', type=float, default=1800)
    ap.add_argument('--workers', type=int, default=16)
    ap.add_argument('--certificate', default=None, help='write rows + LP duals to this JSON and stop')
    ap.add_argument('--mip', choices=['mip', 'lp'], default=None, help='re-solve with a MIP solver (or its LP relaxation)')
    ap.add_argument('--check', default=None, help='schedule.json that must be feasible in the relaxation (validation)')
    a = ap.parse_args()
    inst = wb.INST = load_instance(a.input)
    s = inst.sched
    disc = {pid: info.discipline for pid, info in s.providers.items()}
    caps = wb.capacity_limits(inst)
    m = cp_model.CpModel()
    prov_load = defaultdict(list)
    prov_count = defaultdict(list)
    pd_minutes = defaultdict(list)
    pd_contrib = defaultdict(list)
    xs_by_cand = {}
    z_by = {}
    by_group = defaultdict(list)
    by_group_week = defaultdict(list)
    by_demand = defaultdict(list)
    by_demand_day = defaultdict(list)
    for c in s.candidates:
        if c.is_unlinked:
            continue
        x = m.NewBoolVar('')
        xs_by_cand[c.id] = x
        if c.is_group:
            by_group[c.group_id].append(x)
            by_group_week[(c.patient_id, c.reut_code or c.group_id)].append(x)
        if not c.is_group and c.demand_key is not None:
            by_demand[c.demand_key].append(x)
            by_demand_day[(c.demand_key, c.day)].append(x)
        dur = min(c.duration_options) if c.duration_options else 1
        key = (c.patient_id, c.day)
        pd_minutes[key].append(dur * x)
        mandatory = tuple(c.mandatory_provider_ids)
        if c.billable_contribution:
            k = 1
            if len(mandatory) >= 2:
                k = max(1, len({disc.get(p) for p in (*mandatory, *c.optional_provider_ids, *c.eligible_provider_ids)}))
            pd_contrib[key].append(k * x)
        if c.no_provider or c.is_group:
            continue
        for pid in mandatory:
            prov_load[(pid, c.day)].append(dur * x)
            prov_count[(pid, c.day)].append(x)
        eligible = [p for p in c.eligible_provider_ids if p not in mandatory]
        if eligible and not mandatory:
            zs = []
            for pid in eligible:
                z = m.NewBoolVar('')
                z_by[(c.id, pid)] = z
                prov_load[(pid, c.day)].append(dur * z)
                prov_count[(pid, c.day)].append(z)
                zs.append(z)
            m.Add(sum(zs) == x)
    for g, xs in by_group.items():
        mn, mx = s.group_caps.get(g, (0, len(xs)))
        m.Add(sum(xs) <= mx)
    gw = getattr(s, 'group_weekly_caps', {}) or {}
    n_gw = 0
    for (p, code), xs in by_group_week.items():
        cap = gw.get((p, code))
        if cap is not None:
            m.Add(sum(xs) <= cap)
            n_gw += 1
    print(f'groups {len(by_group)}, weekly group caps applied {n_gw} of {len(gw)}', flush=True)
    for dk, xs in by_demand.items():
        target = s.demand_targets.get(dk)
        if target is not None:
            m.Add(sum(xs) <= target)
    for (dk, d), xs in by_demand_day.items():
        cap = s.demand_daily_caps.get(dk)
        if cap is not None:
            m.Add(sum(xs) <= cap)
    for (pid, d), terms in prov_load.items():
        info = s.providers.get(pid)
        if info is None:
            continue
        avail = overlap(info.availability or (), d * DAY_STEPS, (d + 1) * DAY_STEPS) if info.availability else DAY_STEPS
        m.Add(sum(terms) <= avail)
        if info.daily_session_cap:
            m.Add(sum(prov_count[(pid, d)]) <= info.daily_session_cap)
        if (info.index, d) in caps:
            m.Add(sum(prov_count[(pid, d)]) <= caps[(info.index, d)])
    for (p, d), terms in pd_minutes.items():
        win = s.patient_day_windows.get(p, {}).get(d)
        if win is not None:
            m.Add(sum(terms) <= win[1] - win[0])
    thr = s.billable_day_threshold
    b = {}
    for key, terms in pd_contrib.items():
        if len(terms) == 0:
            continue
        v = m.NewBoolVar('')
        m.Add(sum(terms) >= thr * v)
        b[key] = v
    from rehabilitation_allocation.rehab_cpsat.model.scheduling import exceedable_day_caps
    weekly = exceedable_day_caps(s) if s.allow_days_over_cap else {}
    by_p = defaultdict(list)
    for (p, d), v in b.items():
        by_p[p].append(v)
    counted = []
    for p, vs in by_p.items():
        cap = weekly.get(p)
        if cap is not None:
            cv = m.NewIntVar(0, min(cap, len(vs)), '')
            m.Add(cv <= sum(vs))
            counted.append(cv)
    if counted and a.capped_floor:
        m.Add(sum(counted) >= a.capped_floor)
    if a.check:
        import json
        rows = {r['cand_id']: r for r in json.load(open(a.check))}
        for cid, x in xs_by_cand.items():
            m.Add(x == (1 if cid in rows else 0))
        for (cid, pid), z in z_by.items():
            if cid in rows and rows[cid].get('provider') is not None:
                m.Add(z == (1 if rows[cid]['provider'] == pid else 0))
    m.Maximize(sum(b.values()))
    if a.certificate:
        export_certificate(m, a.certificate)
        return
    if a.mip:
        mip_bound(m, a)
        return
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = a.workers
    solver.parameters.max_time_in_seconds = a.seconds
    solver.parameters.log_search_progress = False
    st = solver.Solve(m)
    print(f'relaxation: {solver.StatusName(st)}; best {solver.ObjectiveValue():.0f}; upper bound {solver.BestObjectiveBound():.0f} '
          f'({len(b)} patient-days that can reach the threshold)', flush=True)


if __name__ == '__main__':
    main()
