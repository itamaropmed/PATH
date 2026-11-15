"""Lower bound for a Reuth week by column generation over the PATH hypergraph master.

Master LP (whole week, maximise sum z_p x_p; production objective = empty - sum z):
  conv(k)        sum_{p in P_k} x_p = 1                              one pathway per patient-day
  occ(i,t)       pathways + group leaders y_g + rest-shift placements q <= 1
  eq(r,t)        equipment use <= capacity - constant group-window use
  dem(d)         weekly demand <= target          load(i)  sessions <= max_capacity
  seat(k,g)      sum_{p in P_k seated in g} x_p <= y_g
  gany/gmin/gmax(g)  y_g <= seats,  min y_g <= seats <= max y_g
  shift(s)       sum q = 1 per provider rest shift
  locks          tier fulfilment, held priority groups, billable days >= the incumbent's (production's
                 lexicographic tiers, proven optimal by its presolve); --no-locks drops them

Pricing: for each patient-day, min over ALL its schedules of (sub-model objective + dual prices of the
rows it touches), solved by CP-SAT on the production sub-model with exact busy/equipment indicators.
The Lagrangian bound  UB = z_LP + sum_k max(0, max reduced cost of P_k)  is valid at every iteration
(pricing uses CP-SAT's own lower bound, so an unfinished pricing solve keeps it valid); production
objective >= empty - UB. Columns with positive reduced cost join the LP and it is solved again.

Usage: python -m path.bound <run_dir> [--seconds 1800] [--procs 16] [--no-locks]
  <run_dir> holds input.json, schedule.json (incumbent) and optionally pool.pkl.
Writes <run_dir>/bound.json (or bound_nolocks.json).
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import pickle
import time
from collections import Counter, defaultdict

from ortools.linear_solver import pywraplp
from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.candidates import raw_treatment_code
from rehabilitation_allocation.rehab_cpsat.model.objective import tier_coefficient

from path.core import Session, load_instance, make_pathway, sub_model
from path.master import group_occupancy, group_resource_usage
from path.prod import evaluate_schedule, full_model

INST = None
_PRICING: dict = {}


def _domain_values(proto, var) -> list[int]:
    i = var.Index()
    dom = list(proto.variables[i].domain)
    vals = []
    for a, b in zip(dom[::2], dom[1::2]):
        vals.extend(range(a, b + 1))
    return vals


class Pricing:
    """The patient-day sub-model plus exact indicators for every hyperedge a pathway can touch."""

    def __init__(self, inst, key):
        self.key = key
        sm = sub_model(inst, key)
        self.sm = sm
        m = cp_model.CpModel()
        m.Proto().copy_from(sm.proto)
        m.ClearHints()
        self.m = m
        proto = sm.proto
        sched = inst.sched
        self.terms: list[tuple[tuple, object, float]] = []
        busy: dict[tuple[int, int], cp_model.IntVar] = {}
        lit = sm.built.billable_literals.get(key)
        if lit is not None:
            self.terms.append((('bill',), lit, 1.0))
        for c in inst.by_pd[key]:
            sv = sm.built.session_vars[c.id]
            pres = sv.present
            if c.is_group:
                self.terms.append((('seat', c.group_id), pres, 1.0))
                continue
            self.terms.append((('dem', c.demand_key), pres, 1.0))
            if c.priority is not None:
                self.terms.append((('tier', c.priority), pres, float(tier_coefficient(c.priority_multiplier))))
            staff: dict[str, cp_model.IntVar] = {}
            if sv.provider is not None:
                bs = []
                for pidx in _domain_values(proto, sv.provider):
                    b = m.NewBoolVar('')
                    m.Add(sv.provider == pidx).OnlyEnforceIf(b)
                    bs.append(b)
                    staff[inst.provider_by_index[pidx]] = b
                m.Add(sum(bs) == pres)
            for pid, att in sv.required_attendance.items():
                if pid in staff:
                    s = m.NewBoolVar('')
                    m.AddImplication(staff[pid], s)
                    m.AddImplication(att, s)
                    staff[pid] = s
                else:
                    staff[pid] = att
            for pid, s in staff.items():
                self.terms.append((('load', sched.providers[pid].index), s, 1.0))
            ws = []
            resources = inst.resource_by_code.get(raw_treatment_code(c) or '', ())
            durs = _domain_values(proto, sv.duration)
            for st in _domain_values(proto, sv.start):
                for d in durs:
                    w = m.NewBoolVar('')
                    m.Add(sv.start == st).OnlyEnforceIf(w)
                    m.Add(sv.duration == d).OnlyEnforceIf(w)
                    ws.append(w)
                    for r in resources:
                        for t in range(st, st + d):
                            self.terms.append((('eq', r, t), w, 1.0))
                    lo = st - c.provider_gap_buffer_before_steps
                    hi = st + d + c.provider_gap_buffer_after_steps
                    for pid, s in staff.items():
                        pidx = sched.providers[pid].index
                        for t in range(lo, hi):
                            u = busy.get((pidx, t))
                            if u is None:
                                u = busy[(pidx, t)] = m.NewBoolVar('')
                                self.terms.append((('occ', pidx, t), u, 1.0))
                            m.AddBoolOr([w.Not(), s.Not(), u])
            m.Add(sum(ws) == pres)
        self.base = sm.built.weighted_objective

    def solve(self, duals: dict, seconds: float, seed: int):
        """min sub-objective + sum dual * row usage: (CP-SAT lower bound, sessions of the best schedule or None)."""
        coef: dict = defaultdict(float)
        for row, var, a in self.terms:
            y = duals.get(row, 0.0) if row[0] != 'seat' else duals.get(('seat', self.key, row[1]), 0.0) + sum(
                duals.get((r, row[1]), 0.0) for r in ('gany', 'gmin', 'gmax'))
            if y:
                coef[var.Index()] += y * a
        expr = self.base + sum(c * self.m.GetIntVarFromProtoIndex(i) for i, c in coef.items() if abs(c) > 1e-12)
        self.m.Minimize(expr)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.max_time_in_seconds = seconds
        solver.parameters.random_seed = seed
        status = solver.Solve(self.m)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return solver.BestObjectiveBound(), None, solver.StatusName(status)
        sessions = []
        for c in INST.by_pd[self.key]:
            sv = self.sm.built.session_vars[c.id]
            if not solver.Value(sv.present):
                continue
            prov = INST.provider_by_index[solver.Value(sv.provider)] if sv.provider is not None else None
            att = tuple(sorted(pid for pid, a in sv.required_attendance.items() if solver.Value(a)))
            sessions.append(Session(c.id, solver.Value(sv.start), solver.Value(sv.duration), prov, att))
        return solver.BestObjectiveBound(), tuple(sessions), solver.StatusName(status)


def price(args):
    key, duals, seconds, seed = args
    p = _PRICING.get(key)
    if p is None:
        p = _PRICING[key] = Pricing(INST, key)
    lb, sessions, status = p.solve(duals, seconds, seed)
    path = make_pathway(INST, key, sessions, 'price') if sessions is not None else None
    return key, lb, path, status, p.sm.empty_value


def columns(p):
    """Rows a pathway touches, with coefficients (conv excluded)."""
    rows = [(('occ', i, t), 1.0) for i, t in p.occupancy]
    rows += [(('eq', r, t), float(u)) for (r, t), u in p.equipment]
    rows += [(('dem', d), float(u)) for d, u in p.demand]
    rows += [(('load', i), float(u)) for i, u in p.load]
    rows += [(('tier', pr), float(w)) for pr, w in p.tier]
    if p.billable:
        rows.append((('bill',), 1.0))
    for g in p.seats:
        rows += [(('seat', p.key, g), 1.0), (('gany', g), 1.0), (('gmin', g), 1.0), (('gmax', g), 1.0)]
    return rows


class MasterLP:
    def __init__(self, inst, incumbent, locks: bool):
        self.inst = inst
        sched = inst.sched
        self.lp = lp = pywraplp.Solver.CreateSolver('GLOP')
        inf = lp.infinity()
        self.rows: dict = {}
        self.cols: list = []
        self.sig: set = set()

        def row(key, lo, hi):
            r = self.rows.get(key)
            if r is None:
                r = self.rows[key] = lp.Constraint(lo, hi)
            return r

        for k in inst.by_pd:
            row(('conv', k), 1, 1)
        self._occ = lambda i, t: row(('occ', i, t), -inf, 1)
        fixed_eq = group_resource_usage(inst)
        self._eq = lambda r, t: row(('eq', r, t), -inf, sched.resource_caps[r][0] - fixed_eq.get((r, t), 0))
        self._dem = lambda d: row(('dem', d), -inf, sched.demand_targets.get(d, 10 ** 6))
        cap = {info.index: info.max_capacity for info in sched.providers.values()}
        self._load = lambda i: row(('load', i), -inf, cap[i] if cap[i] > 0 else 10 ** 6)
        if locks:
            t_inc: Counter = Counter()
            for p in incumbent.values():
                t_inc.update(dict(p.tier))
            for pr, v in t_inc.items():
                row(('tier', pr), v, inf)
            row(('bill',), sum(p.billable for p in incumbent.values()), inf)
        self.locks = locks
        self.y = {}
        held_prio = 0
        for gid, cs in inst.group_cands.items():
            y = lp.NumVar(0, 1, f'y_{gid}')
            self.y[gid] = y
            mn, mx = sched.group_caps.get(gid, (0, len(cs)))
            row(('gany', gid), 0, inf).SetCoefficient(y, -1)
            row(('gmin', gid), 0, inf).SetCoefficient(y, -mn)
            row(('gmax', gid), -inf, 0).SetCoefficient(y, -mx)
            for k in {(c.patient_id, c.day) for c in cs}:
                row(('seat', k, gid), -inf, 0).SetCoefficient(y, -1)
            leaders, steps = group_occupancy(inst, gid)
            for i in leaders:
                for t in steps:
                    self._occ(i, t).SetCoefficient(y, 1)
            c0 = cs[0]
            if locks and c0.priority is not None:
                held = any(gid in incumbent[(c.patient_id, c.day)].seats for c in cs if (c.patient_id, c.day) in incumbent)
                held_prio += held
                row(('gtier',), 0, inf).SetCoefficient(y, 1)
        if locks and ('gtier',) in self.rows:
            self.rows[('gtier',)].SetLb(held_prio)
        n = 0
        for pid, info in sched.providers.items():
            for e, l, d in info.provider_shifts:
                if d <= 0 or l - e < d:
                    continue
                r = row(('shift', pid, e, l, d), 1, 1)
                for t0 in range(e, l - d + 1):
                    q = lp.NumVar(0, 1, f'q{n}')
                    n += 1
                    r.SetCoefficient(q, 1)
                    for t in range(t0, t0 + d):
                        self._occ(info.index, t).SetCoefficient(q, 1)
        self.objective = lp.Objective()
        self.objective.SetMaximization()

    def add(self, p) -> bool:
        if p is None or p.signature in self.sig:
            return False
        self.sig.add(p.signature)
        x = self.lp.NumVar(0, self.lp.infinity(), '')
        self.objective.SetCoefficient(x, p.z)
        self.rows[('conv', p.key)].SetCoefficient(x, 1)
        for (kind, *rest), a in columns(p):
            key = (kind, *rest)
            r = self.rows.get(key)
            if r is None:
                if kind == 'occ':
                    r = self._occ(*rest)
                elif kind == 'eq':
                    r = self._eq(*rest)
                elif kind == 'dem':
                    r = self._dem(*rest)
                elif kind == 'load':
                    r = self._load(*rest)
                else:
                    continue
            r.SetCoefficient(x, a)
        self.cols.append((x, p))
        return True

    def solve(self):
        status = self.lp.Solve()
        if status != pywraplp.Solver.OPTIMAL:
            raise RuntimeError(f'LP status {status}')
        duals = {k: r.dual_value() for k, r in self.rows.items()}
        return self.objective.Value(), duals

    def check_reduced_costs(self, duals, n=200):
        worst = 0.0
        for x, p in self.cols[:: max(1, len(self.cols) // n)]:
            rc = p.z - duals[('conv', p.key)] - sum(duals.get(k, 0.0) * a for k, a in columns(p))
            worst = max(worst, abs(rc - x.reduced_cost()))
        return worst


def main():
    global INST
    ap = argparse.ArgumentParser()
    ap.add_argument('run_dir')
    ap.add_argument('--seconds', type=float, default=1800)
    ap.add_argument('--procs', type=int, default=16)
    ap.add_argument('--price-seconds', type=float, default=10)
    ap.add_argument('--no-locks', action='store_true')
    a = ap.parse_args()
    os.umask(0o077)
    t0 = time.monotonic()
    out = os.path.join(a.run_dir, 'bound_nolocks.json' if a.no_locks else 'bound.json')
    log = open(os.path.join(a.run_dir, 'bound_nolocks.log' if a.no_locks else 'bound.log'), 'a')

    def say(msg):
        line = f'{time.monotonic() - t0:8.1f}s {msg}'
        print(line, flush=True)
        log.write(line + '\n')
        log.flush()

    inst = INST = load_instance(os.path.join(a.run_dir, 'input.json'))
    fm = full_model(inst)
    _, empty_obj, _ = evaluate_schedule(inst, fm, {}, workers=8)
    sessions = [Session(s['cand_id'], s['start'], s['duration'], s['provider'], tuple(s['attendees']))
                for s in json.load(open(os.path.join(a.run_dir, 'schedule.json')))]
    by_key = defaultdict(list)
    for s in sessions:
        c = inst.cands[s.cand_id]
        by_key[(c.patient_id, c.day)].append(s)
    incumbent = {k: make_pathway(inst, k, tuple(by_key.get(k, ())), 'incumbent') for k in inst.by_pd}
    inc_obj = empty_obj - sum(p.z for p in incumbent.values())
    say(f'incumbent {inc_obj}, empty {empty_obj}, locks={not a.no_locks}')

    master = MasterLP(inst, incumbent, locks=not a.no_locks)
    for k in inst.by_pd:
        master.add(make_pathway(inst, k, (), 'empty'))
    for p in incumbent.values():
        master.add(p)
    pool_path = os.path.join(a.run_dir, 'pool.pkl')
    if os.path.exists(pool_path):
        for p in pickle.load(open(pool_path, 'rb'))['pool'].values():
            master.add(p)
    say(f'master LP: {len(master.cols)} columns, {len(master.rows)} rows')

    procs = mp.get_context('fork').Pool(a.procs)
    best_lb = -math.inf
    history = []
    it = 0
    while True:
        z_lp, duals = master.solve()
        rc_err = master.check_reduced_costs(duals)
        lp_lb = empty_obj - z_lp
        jobs = [(k, duals, a.price_seconds, it) for k in sorted(inst.by_pd)]
        gain, added, unfinished = 0.0, 0, 0
        for key, lb, path, status, sub_empty in procs.imap_unordered(price, jobs, chunksize=1):
            rc_max = sub_empty - lb - duals[('conv', key)]
            gain += max(0.0, rc_max)
            unfinished += status != 'OPTIMAL'
            if path is not None:
                rc = path.z - duals[('conv', key)] - sum(duals.get(k, 0.0) * a_ for k, a_ in columns(path))
                if rc > 1e-6 and master.add(path):
                    added += 1
        lagr_lb = empty_obj - (z_lp + gain)
        best_lb = max(best_lb, lagr_lb)
        history.append({'iter': it, 't': time.monotonic() - t0, 'lp_objective': lp_lb, 'lagrangian_bound': lagr_lb,
                        'best_bound': best_lb, 'columns': len(master.cols), 'added': added,
                        'pricing_unfinished': unfinished, 'rc_check_error': rc_err})
        say(f'iter {it}: LP {lp_lb:.2f}  Lagrangian {lagr_lb:.2f}  best bound {best_lb:.2f}  '
            f'columns {len(master.cols)} (+{added})  unfinished pricing {unfinished}  rc check {rc_err:.1e}')
        json.dump({'incumbent': inc_obj, 'bound': best_lb, 'bound_int': math.ceil(best_lb - 1e-6),
                   'gap': (inc_obj - best_lb) / inc_obj, 'locks': not a.no_locks, 'converged': added == 0 and gain < 1e-6,
                   'history': history}, open(out, 'w'), indent=1)
        it += 1
        if added == 0 or time.monotonic() - t0 > a.seconds:
            break
    procs.terminate()
    say(f'done: bound {best_lb:.2f} (incumbent {inc_obj}, gap {(inc_obj - best_lb) / inc_obj:.2%})')


if __name__ == '__main__':
    main()
