"""Lower bound for a Beit Loewenstein week by column generation over patient-week columns.

Master LP (maximise sum z_c x_c with z_c = -cost(c); production objective = -sum z - group constant):
  conv(p)        sum over p's columns x = 1                           one week per patient
  occ(i,t)       columns + group leaders y_g <= 1                     therapist time
  eq(r,t)        equipment use <= capacity - constant group-window use
  load(i)        sessions staffed <= max_capacity
  cap(i,d)       individual sessions delivered by i on day d <= the input's hard capacity rule
  seat(p,g)      p's columns seated in g <= y_g
  gany/gmin/gmax(g)  y_g <= seats,  min y_g <= seats <= max y_g;  required groups y_g = 1
  locks          priority-tier fulfilment and held priority groups at least the incumbent's, billable days at
                 least the incumbent's (production's lexicographic steps); --no-locks drops them

Pricing, per patient: min over all of the patient's weeks of (week sub-model objective + dual prices of the rows
it touches), by CP-SAT on production's patient-week model with exact indicators. Lagrangian bound
UB = z_LP + sum_p max(0, max reduced cost) is valid at every iteration (pricing uses CP-SAT's lower bound).

Usage: python -m path.week_bound INPUT SCHEDULE_JSON OUT_DIR [--seconds 3600] [--procs 16] [--no-locks]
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

from path.core import Session, attendance, load_instance
from path.master import group_occupancy, group_resource_usage
from path.week import group_constant, make_column, patients, split_schedule, week_model

INST = None
_PRICING: dict = {}
BILLABLE = {'on': False, 'caps': {}}


def column_value(col) -> float:
    """The master's (maximised) objective coefficient of a column."""
    return col.billable_days if BILLABLE['on'] else -col.cost


def _domain_values(proto, var) -> list[int]:
    dom = list(proto.variables[var.Index()].domain)
    vals = []
    for a, b in zip(dom[::2], dom[1::2]):
        vals.extend(range(a, b + 1))
    return vals


def capacity_limits(inst) -> dict[tuple[int, int], int]:
    sched = inst.sched
    limits = {}
    for rule in sched.capacity_rules:
        info = sched.providers.get(rule.provider_id)
        if info is None:
            continue
        day = (rule.day - sched.time_reference.date()).days
        key = (info.index, day)
        limits[key] = min(limits.get(key, rule.limit), rule.limit)
    return limits


def column_rows(inst, col) -> list[tuple[tuple, float]]:
    """Rows a column touches, with coefficients (conv excluded)."""
    rows = [(('occ', i, t), 1.0) for i, t in col.occupancy]
    rows += [(('eq', r, t), float(u)) for (r, t), u in col.equipment]
    rows += [(('load', i), float(u)) for i, u in col.load]
    rows += [(('cap', i, d), float(u)) for (i, d), u in col.delivered]
    tier: Counter = Counter()
    for s in col.sessions:
        c = inst.cands[s.cand_id]
        if not c.is_group and c.priority is not None:
            tier[c.priority] += tier_coefficient(c.priority_multiplier)
    rows += [(('tier', pr), float(w)) for pr, w in tier.items()]
    if col.billable_days:
        rows.append((('bill',), float(col.billable_days)))
    for g in col.seats:
        rows += [(('seat', col.patient, g), 1.0), (('gany', g), 1.0), (('gmin', g), 1.0), (('gmax', g), 1.0)]
    return rows


class Pricing:
    """The patient-week sub-model plus exact indicators for every row a week can touch."""

    def __init__(self, inst, patient):
        self.patient = patient
        wm = week_model(inst, patient)
        self.wm = wm
        m = cp_model.CpModel()
        m.Proto().copy_from(wm.proto)
        m.ClearHints()
        self.m = m
        proto = wm.proto
        sched = inst.sched
        caps = capacity_limits(inst)
        self.terms: list[tuple[tuple, object, float]] = []
        busy: dict[tuple[int, int], cp_model.IntVar] = {}
        for d in wm.days:
            lit = wm.built.billable_literals.get((patient, d))
            if lit is not None:
                self.terms.append((('bill',), lit, 1.0))
        for cid, sv in wm.built.session_vars.items():
            c = sv.candidate
            pres = sv.present
            if c.is_group:
                self.terms.append((('seat', c.group_id), pres, 1.0))
                continue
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
                    if (pidx, c.day) in caps:
                        self.terms.append((('cap', pidx, c.day), b, 1.0))
                m.Add(sum(bs) == pres)
            for pid, att in attendance(sv).items():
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
        self.base = wm.built.weighted_objective
        if BILLABLE['on']:
            lits = [lit for (p, _), lit in wm.built.billable_literals.items() if p == patient]
            self.base = -sum(lits)
            cap = BILLABLE['caps'].get(patient)
            if cap is not None and lits:
                counted = m.NewIntVar(0, min(cap, len(lits)), 'counted')
                m.Add(counted <= sum(lits))
                self.terms.append((('capped',), counted, 1.0))

    def solve(self, duals: dict, seconds: float, seed: int, workers: int = 1):
        coef: dict = defaultdict(float)
        for row, var, a in self.terms:
            if row[0] == 'seat':
                g = row[1]
                y = duals.get(('seat', self.patient, g), 0.0) + sum(duals.get((r, g), 0.0) for r in ('gany', 'gmin', 'gmax'))
            else:
                y = duals.get(row, 0.0)
            if y:
                coef[var.Index()] += y * a
        expr = self.base + sum(c * self.m.GetIntVarFromProtoIndex(i) for i, c in coef.items() if abs(c) > 1e-12)
        self.m.Minimize(expr)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = workers
        solver.parameters.max_time_in_seconds = seconds
        solver.parameters.random_seed = seed
        status = solver.Solve(self.m)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return solver.BestObjectiveBound(), None, solver.StatusName(status)
        sessions = []
        for cid, sv in self.wm.built.session_vars.items():
            if not solver.Value(sv.present):
                continue
            prov = INST.provider_by_index[solver.Value(sv.provider)] if sv.provider is not None else None
            att = tuple(sorted(pid for pid, a in attendance(sv).items() if solver.Value(a)))
            sessions.append(Session(cid, solver.Value(sv.start), solver.Value(sv.duration), prov, att))
        return solver.BestObjectiveBound(), tuple(sessions), solver.StatusName(status)


def price(args):
    patient, duals, seconds, seed = args
    p = _PRICING.get(patient)
    if p is None:
        p = _PRICING[patient] = Pricing(INST, patient)
    lb, sessions, status = p.solve(duals, seconds, seed)
    col = make_column(INST, patient, sessions, 'price') if sessions is not None else None
    return patient, lb, col, status


class MasterLP:
    def __init__(self, inst, incumbent: dict, locks: bool):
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

        self.row = row
        for p in patients(inst):
            row(('conv', p), 1, 1)
        fixed_eq = group_resource_usage(inst)
        cap = {info.index: info.max_capacity for info in sched.providers.values()}
        caps = capacity_limits(inst)
        self.makers = {
            'occ': lambda i, t: row(('occ', i, t), -inf, 1),
            'eq': lambda r, t: row(('eq', r, t), -inf, sched.resource_caps[r][0] - fixed_eq.get((r, t), 0)),
            'load': lambda i: row(('load', i), -inf, cap[i] if cap[i] > 0 else 10 ** 6),
            'cap': lambda i, d: row(('cap', i, d), -inf, caps[(i, d)]) if (i, d) in caps else None,
        }
        if locks:
            t_inc: Counter = Counter()
            for col in incumbent.values():
                for (kind, *rest), a in column_rows(inst, col):
                    if kind == 'tier':
                        t_inc[rest[0]] += a
            for pr, v in t_inc.items():
                row(('tier', pr), v, inf)
            if not BILLABLE['on']:
                row(('bill',), sum(c.billable_days for c in incumbent.values()), inf)
        if BILLABLE['on'] and BILLABLE.get('capped_floor') is not None:
            row(('capped',), BILLABLE['capped_floor'], inf)
        self.y = {}
        self.y_rows: dict[str, list[tuple[tuple, float]]] = defaultdict(list)
        held_prio = 0
        for gid, cs in inst.group_cands.items():
            y = lp.NumVar(1 if gid in sched.required_group_ids else 0, 1, f'y_{gid}')
            self.y[gid] = y
            mn, mx = sched.group_caps.get(gid, (0, len(cs)))
            yr = self.y_rows[gid]
            for key, lo, hi, a in ((('gany', gid), 0, inf, -1), (('gmin', gid), 0, inf, -mn), (('gmax', gid), -inf, 0, -mx)):
                row(key, lo, hi).SetCoefficient(y, a)
                yr.append((key, a))
            for p in {c.patient_id for c in cs}:
                row(('seat', p, gid), -inf, 0).SetCoefficient(y, -1)
                yr.append((('seat', p, gid), -1))
            leaders, steps = group_occupancy(inst, gid)
            for i in leaders:
                for t in steps:
                    self.makers['occ'](i, t).SetCoefficient(y, 1)
                    yr.append((('occ', i, t), 1))
            if locks and cs[0].priority is not None:
                held_prio += any(gid in col.seats for col in incumbent.values())
                row(('gtier',), 0, inf).SetCoefficient(y, 1)
                yr.append((('gtier',), 1))
        if locks and ('gtier',) in self.rows:
            self.rows[('gtier',)].SetLb(held_prio)
        self.objective = lp.Objective()
        self.objective.SetMaximization()

    def add(self, col) -> bool:
        if col is None or col.signature in self.sig:
            return False
        self.sig.add(col.signature)
        x = self.lp.NumVar(0, self.lp.infinity(), '')
        self.objective.SetCoefficient(x, column_value(col))
        self.rows[('conv', col.patient)].SetCoefficient(x, 1)
        rows = column_rows(self.inst, col)
        if BILLABLE['on'] and col.patient in BILLABLE['caps']:
            rows = [*rows, (('capped',), min(BILLABLE['caps'][col.patient], col.billable_days))]
        for (kind, *rest), a in rows:
            key = (kind, *rest)
            r = self.rows.get(key)
            if r is None and kind in self.makers:
                r = self.makers[kind](*rest)
            if r is not None:
                r.SetCoefficient(x, a)
        self.cols.append((x, col))
        return True

    def solve(self):
        status = self.lp.Solve()
        if status != pywraplp.Solver.OPTIMAL:
            raise RuntimeError(f'LP status {status}')
        return self.objective.Value(), {k: r.dual_value() for k, r in self.rows.items()}

    def lagrangian(self, duals: dict, pricing_lb: dict) -> float:
        """Upper bound on the LP (maximisation) for any sign-valid duals: pi.b + per patient the best week's
        reduced value (from pricing's lower bound) + each group node at its better bound."""
        total = 0.0
        for key, r in self.rows.items():
            if key[0] == 'conv':
                continue
            pi = duals.get(key, 0.0)
            if pi > 0:
                total += pi * r.ub()
            elif pi < 0:
                total += pi * r.lb()
        for p, lb in pricing_lb.items():
            total += -lb
        for gid, y in self.y.items():
            rc = -sum(duals.get(k, 0.0) * a for k, a in self.y_rows[gid])
            total += max(rc * y.lb(), rc * y.ub())
        return total

    def reduced_cost(self, duals, col) -> float:
        rows = column_rows(self.inst, col)
        if BILLABLE['on'] and col.patient in BILLABLE['caps']:
            rows = [*rows, (('capped',), min(BILLABLE['caps'][col.patient], col.billable_days))]
        return column_value(col) - duals[('conv', col.patient)] - sum(duals.get(k, 0.0) * a for k, a in rows)


def read_sessions(path: str) -> list[Session]:
    return [Session(s['cand_id'], s['start'], s['duration'], s.get('provider'), tuple(s.get('attendees') or ()))
            for s in json.load(open(path))]


def main():
    global INST
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule', help='incumbent schedule.json (sets the locks and seeds the pool)')
    ap.add_argument('out')
    ap.add_argument('--extra', nargs='*', default=[], help='more schedule.json files to seed the column pool')
    ap.add_argument('--seconds', type=float, default=3600)
    ap.add_argument('--procs', type=int, default=16)
    ap.add_argument('--price-seconds', type=float, default=20)
    ap.add_argument('--no-locks', action='store_true')
    ap.add_argument('--billable', action='store_true', help='bound total billable days instead of the weighted objective')
    ap.add_argument('--capped-floor', type=int, default=None, help='with --billable: capped billable days at least this')
    ap.add_argument('--alpha', type=float, default=0.8, help='dual smoothing toward the best Lagrangian duals')
    a = ap.parse_args()
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.monotonic()
    tag = 'bound_nolocks' if a.no_locks else 'bound'
    log = open(os.path.join(a.out, f'{tag}.log'), 'a')

    def say(msg):
        line = f'{time.monotonic() - t0:8.1f}s {msg}'
        print(line, flush=True)
        log.write(line + '\n')
        log.flush()

    inst = INST = load_instance(a.input)
    if a.billable:
        from rehabilitation_allocation.rehab_cpsat.model.scheduling import exceedable_day_caps
        BILLABLE.update(on=True, capped_floor=a.capped_floor,
                        caps=exceedable_day_caps(inst.sched) if inst.sched.allow_days_over_cap else {})
        tag = 'bound_billable'
        log = open(os.path.join(a.out, f'{tag}.log'), 'a')
    gc = group_constant(inst)
    incumbent = split_schedule(inst, read_sessions(a.schedule), 'incumbent')
    inc_obj = sum(c.cost for c in incumbent.values()) - gc
    say(f'incumbent {inc_obj} (billable {sum(c.billable_days for c in incumbent.values())}), locks={not a.no_locks}')

    master = MasterLP(inst, incumbent, locks=not a.no_locks)
    for p in patients(inst):
        master.add(make_column(inst, p, (), 'empty'))
    for col in incumbent.values():
        master.add(col)
    for path in a.extra:
        for col in split_schedule(inst, read_sessions(path), 'extra').values():
            master.add(col)
    say(f'master LP: {len(master.cols)} columns, {len(master.rows)} rows')

    procs = mp.get_context('fork').Pool(a.procs)
    best = -math.inf
    best_ub = math.inf
    center, center_value = None, math.inf
    history = []
    it = 0
    stall = 0
    while True:
        z_lp, duals = master.solve()
        alpha = a.alpha if center is not None else 0.0
        keys = set(duals) | set(center or {})
        price_duals = duals if not alpha else {k: alpha * center.get(k, 0.0) + (1 - alpha) * duals.get(k, 0.0) for k in keys}
        jobs = [(p, price_duals, a.price_seconds, it) for p in patients(inst)]
        lbs, added, unfinished = {}, 0, 0
        for patient, lb, col, status in procs.imap_unordered(price, jobs, chunksize=1):
            lbs[patient] = lb
            unfinished += status != 'OPTIMAL'
            if col is not None and master.reduced_cost(duals, col) > 1e-6 and master.add(col):
                added += 1
        value = master.lagrangian(price_duals, lbs)
        if BILLABLE['on']:
            if value < center_value:
                center, center_value = price_duals, value
            best_ub = min(best_ub, value)
            history.append({'iter': it, 't': time.monotonic() - t0, 'lp': z_lp, 'lagrangian': value, 'bound': best_ub,
                            'columns': len(master.cols), 'added': added, 'pricing_unfinished': unfinished})
            say(f'iter {it}: LP {z_lp:.2f}  Lagrangian {value:.2f}  billable bound {best_ub:.2f} (int {math.floor(best_ub + 1e-6)})'
                f'  columns {len(master.cols)} (+{added})  unfinished pricing {unfinished}')
            json.dump({'incumbent_billable': sum(c.billable_days for c in incumbent.values()), 'bound': best_ub,
                       'bound_int': math.floor(best_ub + 1e-6), 'capped_floor': a.capped_floor, 'history': history},
                      open(os.path.join(a.out, f'{tag}.json'), 'w'), indent=1)
            it += 1
            if best_ub - z_lp < 0.5 or time.monotonic() - t0 > a.seconds:
                break
            continue
        if value < center_value:
            center, center_value = price_duals, value
            stall = 0
        else:
            stall += 1
        lp_value = -z_lp - gc
        lagrangian = -value - gc
        best = max(best, lagrangian)
        history.append({'iter': it, 't': time.monotonic() - t0, 'lp': lp_value, 'lagrangian': lagrangian, 'bound': best,
                        'alpha': alpha, 'columns': len(master.cols), 'added': added, 'pricing_unfinished': unfinished})
        say(f'iter {it}: LP {lp_value:.2f}  Lagrangian {lagrangian:.2f}  bound {best:.2f}  alpha {alpha}  '
            f'columns {len(master.cols)} (+{added})  unfinished pricing {unfinished}')
        json.dump({'incumbent': inc_obj, 'bound': best, 'bound_int': math.ceil(best - 1e-6),
                   'gap': (inc_obj - best) / inc_obj, 'locks': not a.no_locks,
                   'converged': lp_value - best < 0.5, 'history': history},
                  open(os.path.join(a.out, f'{tag}.json'), 'w'), indent=1)
        pickle.dump([c for _, c in master.cols], open(os.path.join(a.out, 'columns.pkl'), 'wb'))
        it += 1
        if lp_value - best < 0.5 or time.monotonic() - t0 > a.seconds:
            break
    procs.terminate()
    say(f'done: bound {best:.2f} (incumbent {inc_obj}, gap {(inc_obj - best) / inc_obj:.2%})')


if __name__ == '__main__':
    main()
