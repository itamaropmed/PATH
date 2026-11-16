"""Large-neighbourhood search on production's Beit Loewenstein model, with structured neighbourhoods.

Each step frees a set of patient-days and fixes every other candidate at the incumbent, in a fresh copy of
production's full model (so every rule holds by construction), keeps the lexicographic floors (priority-tier
fulfilment and billable days at least the incumbent's), hints the incumbent, and lets CP-SAT minimise production's
weighted objective. Many neighbourhoods run in parallel; each round the best improvement is kept, then any other
improvement on disjoint patients is merged and re-checked in the full model.

Neighbourhoods (chosen adaptively by their past success):
  patients   k random patients, whole week
  provider   the patient-days a random therapist could serve
  day        one day for a random share of patients
  group      a group instance's members and the patients its leader treats that day
  costly     the patients whose weeks cost the most

Usage: python -m path.lns INPUT SCHEDULE_JSON OUT_DIR [--seconds 7200] [--procs 32] [--step-seconds 10]
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import random
import time
from collections import Counter, defaultdict

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.model.objective import tier_coefficient
from rehabilitation_allocation.rehab_cpsat.model.scheduling import exceedable_day_caps

from path.core import Session, load_instance
from path.prod import full_model
from path.week import group_constant, split_schedule

W: dict = {}
CAPPED_BONUS = 200
KINDS = ('patients', 'provider', 'day', 'group', 'costly')


def init_worker(input_path: str, workers: int = 1) -> None:
    W['workers'] = workers
    inst = load_instance(input_path)
    fm = full_model(inst)
    W['inst'] = inst
    W['proto'] = fm.built.model.Proto()
    W['vi'] = fm.var_index
    W['lits'] = [v.Index() for v in fm.built.billable_literals.values()]
    by_patient = defaultdict(list)
    for (pid, _day), v in fm.built.billable_literals.items():
        by_patient[pid].append(v.Index())
    W['lits_by_patient'] = dict(by_patient)
    W['caps'] = ({p: min(c, len(by_patient.get(p, ()))) for p, c in exceedable_day_caps(inst.sched).items()}
                 if inst.sched.allow_days_over_cap else {})
    tier = defaultdict(list)
    for c in inst.sched.candidates:
        if not c.is_group and c.priority is not None and c.id in fm.var_index:
            tier[c.priority].append((fm.var_index[c.id]['present'], tier_coefficient(c.priority_multiplier)))
    W['tier'] = dict(tier)


def capped_days(billable_by_patient: dict) -> int:
    """Billable days counted only up to each patient's weekly cap; 0 when caps may not be exceeded."""
    return sum(min(cap, billable_by_patient.get(pid, 0)) for pid, cap in W['caps'].items())


def values_of(vals: dict, cid: str):
    return vals.get(cid)


def solve(args):
    """Free the patient-days in ``free``; fix the rest at ``vals``; return (objective, vals, billable, tier) or None."""
    vals, free, floors, seconds, seed, mode = (*args, 'weighted') if len(args) == 5 else args
    inst, vi = W['inst'], W['vi']
    m = cp_model.CpModel()
    m.Proto().copy_from(W['proto'])
    proto = m.Proto()

    def fix(i, v):
        dom = proto.variables[i].domain
        dom.clear()
        dom.extend([v, v])

    hints = []
    pindex = {pid: info.index for pid, info in inst.sched.providers.items()}
    for cid, idx in vi.items():
        c = inst.cands[cid]
        v = vals.get(cid)
        assign = {idx['present']: 1 if v else 0}
        if v is not None:
            start, dur, prov, att = v
            assign[idx['start']] = start
            assign[idx['duration']] = dur
            if 'provider' in idx and prov is not None:
                assign[idx['provider']] = pindex[prov]
            for pid, ai in idx['attend'].items():
                assign[ai] = int(pid in att)
        if (c.patient_id, c.day) in free:
            hints.extend(assign.items())
        else:
            for i, val in assign.items():
                fix(i, val)
    for i, val in hints:
        proto.solution_hint.vars.append(i)
        proto.solution_hint.values.append(val)
    billable_floor, tier_floor, capped_floor = (*floors, 0)[:3]
    total = sum(m.GetBoolVarFromProtoIndex(i) for i in W['lits'])
    m.Add(total >= billable_floor)
    for pr, floor in tier_floor.items():
        m.Add(sum(w * m.GetBoolVarFromProtoIndex(i) for i, w in W['tier'].get(pr, ())) >= floor)
    counted = []
    if W['caps'] and (capped_floor or mode in ('billable', 'global_billable', 'global_capped')):
        for pid, cap in W['caps'].items():
            c = m.NewIntVar(0, cap, f'lns_capped_{pid}')
            m.Add(c <= sum(m.GetBoolVarFromProtoIndex(i) for i in W['lits_by_patient'].get(pid, ())))
            counted.append(c)
        m.Add(sum(counted) >= capped_floor)
    if mode in ('billable', 'global_billable'):
        m.ClearObjective()
        m.Minimize(-((len(W['lits']) + 1) * sum(counted) + total))
    if mode == 'global_capped' and counted:
        objective = m.Proto().objective
        for c in counted:
            objective.vars.append(c.Index())
            objective.coeffs.append(-CAPPED_BONUS)
    k = W.get('local_branch', 0)
    if k and mode in ('global', 'global_capped'):
        flips = []
        for cid, idx in vi.items():
            x = m.GetBoolVarFromProtoIndex(idx['present'])
            flips.append(x.Not() if vals.get(cid) else x)
        m.Add(sum(flips) <= k)
    if mode in ('global', 'global_billable', 'global_capped'):
        complete_hint(m, hints, seed)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = W.get('workers', 1)
    solver.parameters.max_memory_in_mb = 200_000
    if hints and W.get('workers', 1) == 1:
        solver.parameters.repair_hint = True
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.random_seed = seed
    harvest = Harvest(m) if mode in ('global', 'global_billable', 'global_capped') else None
    W['harvest'] = harvest.solutions if harvest is not None else []
    status = solver.Solve(m, harvest) if harvest is not None else solver.Solve(m)
    W['last_status'] = solver.StatusName(status)
    W['last_bound'] = solver.BestObjectiveBound()
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    out = read_solution(solver, m)
    billable = sum(solver.Value(m.GetBoolVarFromProtoIndex(i)) for i in W['lits'])
    tier = {pr: sum(w * solver.Value(m.GetBoolVarFromProtoIndex(i)) for i, w in ts) for pr, ts in W['tier'].items()}
    return solver.ObjectiveValue(), out, billable, tier


def complete_hint(m: cp_model.CpModel, hints: list, seed: int) -> None:
    """Replace the hint on ``m`` with a full solution that agrees with ``hints``, found by fixing every hinted variable."""
    fixed = cp_model.CpModel()
    fixed.Proto().copy_from(m.Proto())
    for i, v in hints:
        dom = fixed.Proto().variables[i].domain
        dom.clear()
        dom.extend([v, v])
    fixed.ClearHints()
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = W.get('workers', 1)
    solver.parameters.max_time_in_seconds = 120
    solver.parameters.random_seed = seed
    if solver.Solve(fixed) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return
    m.ClearHints()
    for i, v in enumerate(solver.ResponseProto().solution):
        m.Proto().solution_hint.vars.append(i)
        m.Proto().solution_hint.values.append(v)


class Harvest(cp_model.CpSolverSolutionCallback):
    """Keeps the schedules of a whole-model search's improving solutions (the last ``keep``), for the pathway pool."""

    def __init__(self, m: cp_model.CpModel, keep: int = 12, min_gap: float = 20.0):
        super().__init__()
        self.m, self.keep, self.min_gap = m, keep, min_gap
        self.solutions: list[dict] = []
        self._last = -1e9

    def on_solution_callback(self) -> None:
        if self.WallTime() - self._last < self.min_gap:
            return
        self._last = self.WallTime()
        self.solutions.append(read_solution(self, self.m))
        del self.solutions[:-self.keep]


def read_solution(solver, m: cp_model.CpModel) -> dict:
    """The schedule of a solved copy of the full model: cand_id -> (start, duration, provider, attendees)."""
    inst, vi = W['inst'], W['vi']
    out = {}
    pname = {info.index: pid for pid, info in inst.sched.providers.items()}
    for cid, idx in vi.items():
        if not solver.Value(m.GetBoolVarFromProtoIndex(idx['present'])):
            continue
        prov = pname[solver.Value(m.GetIntVarFromProtoIndex(idx['provider']))] if 'provider' in idx else None
        att = tuple(sorted(pid for pid, ai in idx['attend'].items() if solver.Value(m.GetBoolVarFromProtoIndex(ai))))
        out[cid] = (solver.Value(m.GetIntVarFromProtoIndex(idx['start'])),
                    solver.Value(m.GetIntVarFromProtoIndex(idx['duration'])), prov, att)
    return out


class Neighbourhoods:
    def __init__(self, inst, rng: random.Random):
        self.inst = inst
        self.rng = rng
        self.patients = sorted({p for p, _ in inst.by_pd})
        self.days = sorted({d for _, d in inst.by_pd})
        self.by_provider: dict[str, set] = defaultdict(set)
        for c in inst.sched.candidates:
            for pid in (*c.eligible_provider_ids, *c.mandatory_provider_ids, *c.required_attendee_ids):
                self.by_provider[pid].add((c.patient_id, c.day))
        self.providers = sorted(self.by_provider)
        self.weights = {k: 1.0 for k in KINDS}
        self.size = {'patients': 8, 'provider': 14, 'day': 18, 'group': 14, 'costly': 8, 'billable': 4}
        self.short: list = []

    def week(self, patients):
        return {k for k in self.inst.by_pd if k[0] in patients}

    def pick(self, costs: dict) -> tuple[str, frozenset]:
        kinds = list(self.weights)
        kind = self.rng.choices(kinds, weights=[self.weights[k] for k in kinds])[0]
        n = self.size[kind]
        if kind == 'patients':
            free = self.week(self.rng.sample(self.patients, min(n, len(self.patients))))
        elif kind == 'provider':
            keys = sorted(self.by_provider[self.rng.choice(self.providers)])
            free = set(self.rng.sample(keys, min(len(keys), n * 2)))
        elif kind == 'day':
            d = self.rng.choice(self.days)
            keys = [k for k in self.inst.by_pd if k[1] == d]
            free = set(self.rng.sample(keys, min(len(keys), n * 2)))
        elif kind == 'group':
            gid = self.rng.choice(sorted(self.inst.group_cands))
            cs = self.inst.group_cands[gid]
            day = cs[0].day
            free = {(c.patient_id, c.day) for c in cs}
            for pid in cs[0].mandatory_provider_ids:
                free |= {k for k in self.by_provider.get(pid, ()) if k[1] == day}
            free = set(self.rng.sample(sorted(free), min(len(free), n * 2)))
        elif kind == 'billable' and self.short:
            chosen = self.rng.sample(self.short, min(n, len(self.short)))
            free = self.week(chosen)
            day = self.rng.choice(self.days)
            for pid in self.rng.sample(self.providers, 2):
                free |= {k for k in self.by_provider[pid] if k[1] == day}
            for p in chosen:
                for pid in self.providers:
                    keys = [k for k in self.by_provider[pid] if k[0] == p]
                    if keys and self.rng.random() < 0.15:
                        d = self.rng.choice(keys)[1]
                        free |= {k for k in self.by_provider[pid] if k[1] == d}
        else:
            ranked = sorted(costs, key=lambda p: -costs[p])[: n * 3]
            free = self.week(self.rng.sample(ranked, min(n, len(ranked))))
        return kind, frozenset(free)

    def reward(self, kind: str, gain: float) -> None:
        score = 4.0 if gain > 0 else 0.2
        self.weights[kind] = 0.8 * self.weights[kind] + 0.2 * score


def read_vals(path: str) -> dict:
    return {s['cand_id']: (s['start'], s['duration'], s.get('provider'), tuple(s.get('attendees') or ()))
            for s in json.load(open(path))}


def write_schedule(vals: dict, path: str) -> None:
    rows = [{'cand_id': cid, 'start': v[0], 'duration': v[1], 'provider': v[2], 'attendees': list(v[3])}
            for cid, v in sorted(vals.items())]
    json.dump(rows, open(path, 'w'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule')
    ap.add_argument('out')
    ap.add_argument('--seconds', type=float, default=7200)
    ap.add_argument('--procs', type=int, default=32)
    ap.add_argument('--step-seconds', type=float, default=10)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--scale', type=float, default=1.0, help='multiply every neighbourhood size')
    ap.add_argument('--workers', type=int, default=1, help='CP-SAT workers per neighbourhood solve')
    ap.add_argument('--init-seconds', type=float, default=120, help='budget of the first full solve when SCHEDULE is "none"')
    ap.add_argument('--init-workers', type=int, default=16)
    ap.add_argument('--billable-seconds', type=float, default=0, help='first maximise billable days for this long')
    ap.add_argument('--billable-stall', type=int, default=8, help='end the billable phase after this many rounds without gain')
    ap.add_argument('--max-grow', type=float, default=4.0, help='largest neighbourhood growth when improvements dry up')
    a = ap.parse_args()
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.monotonic()
    log = open(os.path.join(a.out, 'progress.log'), 'a')

    def say(msg):
        line = f'{time.monotonic() - t0:8.1f}s {msg}'
        print(line, flush=True)
        log.write(line + '\n')
        log.flush()

    init_worker(a.input)
    inst = W['inst']
    rng = random.Random(a.seed)
    hoods = Neighbourhoods(inst, rng)
    hoods.size = {k: max(1, int(round(v * a.scale))) for k, v in hoods.size.items()}
    if a.schedule == 'none':
        W['workers'] = a.init_workers
        res = solve(({}, frozenset(inst.by_pd), (0, {}), a.init_seconds, a.seed))
        W['workers'] = a.workers
        say(f'initial full solve ({a.init_seconds:.0f}s, {a.init_workers} workers): objective {res[0]}, billable {res[2]}')
        vals = res[1]
    else:
        vals = read_vals(a.schedule)
    res = solve((vals, frozenset(), (0, {}), 120, 0))
    obj, vals, billable, tier = res
    say(f'start: objective {obj}, billable {billable}, tier {tier}')
    pool = mp.get_context('fork').Pool(a.procs, initializer=init_worker, initargs=(a.input, a.workers))
    rounds = 0
    stats = Counter()
    base_size = dict(hoods.size)
    grow = 1.0
    mode = 'billable' if a.billable_seconds > 0 else 'weighted'
    phase_start = time.monotonic()
    stall = 0

    def score(r):
        return -r[2] if mode == 'billable' else r[0]

    current = -billable if mode == 'billable' else obj
    while time.monotonic() - t0 < a.seconds:
        if mode == 'billable' and (time.monotonic() - phase_start > a.billable_seconds or stall >= a.billable_stall):
            mode, stall = 'weighted', 0
            res = solve((vals, frozenset(), (billable, tier), 120, 0))
            obj, vals, billable, tier = res
            current = obj
            grow = 1.0
            say(f'billable phase done: billable {billable}; weighted objective {obj}')
        hoods.size = {k: max(1, int(round(v * a.scale * grow))) for k, v in base_size.items()}
        cols = split_schedule(inst, [Session(cid, *v) for cid, v in vals.items()], 'inc')
        costs = {p: c.cost for p, c in cols.items()}
        floors = (billable, tier)
        picks = [hoods.pick(costs) for _ in range(a.procs)]
        jobs = [(vals, free, floors, a.step_seconds, rng.randrange(1 << 30), mode) for _, free in picks]
        results = pool.map(solve, jobs, chunksize=1)
        improved = []
        for (kind, free), r in zip(picks, results):
            gain = current - score(r) if r is not None else 0.0
            hoods.reward(kind, gain)
            stats[(mode, kind, gain > 1e-6)] += 1
            if r is not None and gain > 1e-6:
                improved.append((score(r), kind, free, r))
        rounds += 1
        rate = len(improved) / a.procs
        grow = min(grow * 1.3, a.max_grow) if rate < 0.1 else max(grow / 1.15, 0.5) if rate > 0.5 else grow
        if not improved:
            stall += 1
            continue
        improved.sort(key=lambda x: x[0])
        best_score, kind, free, r = improved[0]
        merged, used_patients = dict(r[1]), {p for p, _ in free}
        merged_kinds = [kind]
        for o, k2, f2, r2 in improved[1:]:
            ps = {p for p, _ in f2}
            if ps & used_patients:
                continue
            trial = {cid: v for cid, v in merged.items() if inst.cands[cid].patient_id not in ps}
            trial.update({cid: v for cid, v in r2[1].items() if inst.cands[cid].patient_id in ps})
            check = solve((trial, frozenset(), floors, 60, 0, mode))
            if check is not None and score(check) < best_score - 1e-6:
                merged, best_score, used_patients = check[1], score(check), used_patients | ps
                merged_kinds.append(k2)
        final = solve((merged, frozenset(), floors, 60, 0, mode))
        if final is None or score(final) >= current - 1e-6:
            stall += 1
            continue
        stall = 0
        obj, vals, billable, tier = final
        current = score(final)
        write_schedule(vals, os.path.join(a.out, 'schedule.json'))
        say(f'round {rounds} [{mode}]: objective {obj}, billable {billable}  ({"+".join(merged_kinds)}; '
            f'{len(improved)}/{a.procs} improved, size x{grow:.2f})')
    if mode == 'billable':
        obj, vals, billable, tier = solve((vals, frozenset(), (billable, tier), 120, 0))
    pool.terminate()
    json.dump({'objective': obj, 'billable': billable, 'rounds': rounds, 'elapsed': time.monotonic() - t0,
               'stats': {f'{m_}:{k}:{ok}': n for (m_, k, ok), n in stats.items()}},
              open(os.path.join(a.out, 'result.json'), 'w'), indent=1)
    say(f'done: objective {obj}, billable {billable}, rounds {rounds}')


if __name__ == '__main__':
    main()
