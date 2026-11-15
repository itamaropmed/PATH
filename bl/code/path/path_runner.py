"""PATH on one Reuth input: a pathway hypergraph over patient-days, optimised by CP-SAT masters.

Sources, all running at once and feeding one pathway pool and one elite set:
  CP-SAT threads   production weighted phase; stalled threads restart from elite schedules
  ALNS walkers     adaptive large neighbourhood search on the full production model: free a neighbourhood
                   (therapist-day, related patient-days, time window, group, patients, random), fix the rest,
                   repair with CP-SAT; simulated-annealing acceptance with a falling temperature
  pricing thread   column generation on the master LP: dual prices -> exact pricing of every patient-day ->
                   new pathways; also the running lower bound (path/bound.py)
  PATH loop        generators + day / day-pair masters in parallel (some with noisy pathway values),
                   a crossover master over the pathways of elite schedules; improvements merged and checked

--cores C splits the machine between the sources; each share can be overridden.
Writes <out>/result.json, progress.log, pool.pkl, input.json, schedule.json, output.json, feasibility.json.
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import multiprocessing as mp
import os
import pickle
import queue
import random
import shutil
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from ortools.sat.python import cp_model

from path import bound as B
from path import gen
from path.core import attendance, load_instance, make_pathway
from path.export import export_schedule, sessions_from_pathways, sessions_from_vals
from path.master import lock_value, meets_capped_floor, solve_master, unsupported_coupling, week_cost
from path.prod import evaluate_schedule, full_model, presolve_tiers, solution_to_pathways
from path.billable_step import path_billable_step
from path.cpsat_runner import CpThread, schedule_hints

NEIGHBOURHOODS = ('provider_day', 'related', 'window', 'group', 'patients', 'random')
POOL_PER_KEY = 150
MAX_LP_COLUMNS = 60_000
LP_REBUILD_PER_KEY = 40


def split_cores(c: int) -> dict:
    cp_total = max(4, round(c * 0.375))
    threads = max(1, cp_total // 16)
    alns_total = max(2, c // 8)
    walkers = max(1, alns_total // 4)
    cg = max(1, c // 32)
    gen_procs = max(2, c - cp_total - alns_total - cg - 2)
    return {'cpsat_threads': threads, 'workers': cp_total // threads, 'walkers': walkers,
            'alns_workers': max(1, alns_total // walkers), 'cg_procs': cg, 'gen_procs': gen_procs,
            'master_workers': max(1, gen_procs // 9), 'tier_workers': min(16, c)}


def vals_of_pathways(inst, pathways) -> dict:
    out = {}
    for p in pathways.values():
        for s in p.sessions:
            out[s.cand_id] = (s.start, s.duration,
                              inst.sched.providers[s.provider].index if s.provider is not None else None,
                              tuple(s.attendees))
    return out


def read_vals(built, value) -> dict:
    vals = {}
    for cid, sv in built.session_vars.items():
        if value(sv.present):
            vals[cid] = (value(sv.start), value(sv.duration), value(sv.provider) if sv.provider is not None else None,
                         tuple(sorted(pid for pid, x in attendance(sv).items() if value(x))))
    return vals


class Neighbourhoods:
    def __init__(self, inst):
        self.inst = inst
        self.keys = sorted(inst.by_pd)
        self.by_day = defaultdict(list)
        self.by_patient = defaultdict(list)
        for k in self.keys:
            self.by_day[k[1]].append(k)
            self.by_patient[k[0]].append(k)
        self.groups = sorted(inst.group_cands)

    def pick(self, kind, vals, rng, size):
        inst = self.inst
        users = defaultdict(set)
        spans = defaultdict(list)
        for cid, (start, dur, pidx, att) in vals.items():
            c = inst.cands[cid]
            k = (c.patient_id, c.day)
            spans[k].append((start, start + dur))
            for pid in att:
                users[(inst.sched.providers[pid].index, c.day)].add(k)
            if pidx is not None:
                users[(pidx, c.day)].add(k)
        chosen: list = []

        def grow(day=None):
            pool = self.by_day[day] if day is not None else self.keys
            while len(chosen) < size and len(chosen) < len(pool):
                seed = rng.choice(chosen) if chosen and rng.random() < 0.7 else rng.choice(pool)
                linked = [k for (pidx, d), ks in users.items() if d == seed[1] and seed in ks for k in ks]
                cand = rng.choice(linked) if linked and rng.random() < 0.8 else rng.choice(pool)
                if cand not in chosen:
                    chosen.append(cand)

        if kind == 'provider_day' and users:
            (pidx, day), ks = rng.choice(sorted(users.items(), key=lambda kv: kv[0]))
            chosen.extend(sorted(ks)[:size])
            grow(day)
        elif kind == 'related':
            chosen.append(rng.choice(self.keys))
            grow(chosen[0][1])
        elif kind == 'window':
            day = rng.choice(sorted(self.by_day))
            lo = min((a for k in self.by_day[day] for a, _ in spans.get(k, [])), default=0)
            hi = max((b for k in self.by_day[day] for _, b in spans.get(k, [])), default=lo + 1)
            t = rng.randint(lo, max(lo, hi - 8))
            chosen.extend(k for k in self.by_day[day] if any(a < t + 8 and b > t for a, b in spans.get(k, [])))
            rng.shuffle(chosen)
            del chosen[size:]
            grow(day)
        elif kind == 'group' and self.groups:
            gid = rng.choice(self.groups)
            chosen.extend(sorted({(c.patient_id, c.day) for c in inst.group_cands[gid]})[:size])
            grow(chosen[0][1] if chosen else None)
        elif kind == 'patients':
            pats = sorted(self.by_patient)
            rng.shuffle(pats)
            for p in pats:
                if len(chosen) >= size:
                    break
                chosen.extend(self.by_patient[p])
            del chosen[size:]
        else:
            chosen.extend(rng.sample(self.keys, min(size, len(self.keys))))
        return set(chosen)


class Walker:
    """One ALNS + simulated-annealing walk on the full production model."""

    def __init__(self, idx, ctx):
        self.idx = idx
        self.ctx = ctx
        self.rng = random.Random(ctx['seed'] * 7919 + idx)
        self.cur = None
        self.cur_obj = math.inf
        self.size = ctx['lns_size']
        self.weights = {k: 1.0 for k in NEIGHBOURHOODS}
        self.stats = Counter()
        self.thread = threading.Thread(target=self.loop, daemon=True)

    def temperature(self):
        c = self.ctx
        f = min(1.0, (time.monotonic() - c['t0']) / c['seconds'])
        return c['t_start'] * (c['t_end'] / c['t_start']) ** f

    def loop(self):
        c = self.ctx
        built, inst, nb = c['built'], c['inst'], c['nb']
        while not c['state']['stop'] and time.monotonic() < c['deadline'] - 2:
            gb = c['global_best']()
            if gb is None:
                time.sleep(1)
                continue
            if self.cur is None or (gb[0] < self.cur_obj and self.rng.random() < 0.05):
                self.cur_obj, self.cur = gb
            kinds = list(self.weights)
            kind = self.rng.choices(kinds, [self.weights[k] for k in kinds])[0]
            free = nb.pick(kind, self.cur, self.rng, self.size)
            m = cp_model.CpModel()
            m.Proto().copy_from(c['base_proto'])
            proto = m.Proto()

            def fix(var, val):
                i = var.Index()
                if i < 0:
                    i, val = -i - 1, 1 - val
                d = proto.variables[i].domain
                d.clear()
                d.extend([val, val])

            for cid, sv in built.session_vars.items():
                cand = inst.cands[cid]
                if (cand.patient_id, cand.day) in free:
                    continue
                v = self.cur.get(cid)
                fix(sv.present, 1 if v else 0)
                if v is None:
                    continue
                fix(sv.start, v[0])
                fix(sv.duration, v[1])
                if sv.provider is not None and v[2] is not None:
                    fix(sv.provider, v[2])
                for pid, att in attendance(sv).items():
                    fix(att, 1 if pid in v[3] else 0)
            h = proto.solution_hint
            h.vars.clear()
            h.values.clear()
            for i, val in schedule_hints_vals(built, self.cur):
                h.vars.append(i)
                h.values.append(val)
            s = cp_model.CpSolver()
            s.parameters.num_search_workers = c['alns_workers']
            s.parameters.max_time_in_seconds = c['lns_seconds']
            s.parameters.random_seed = self.rng.randrange(1 << 30)
            status = s.Solve(m)
            self.stats['moves'] += 1
            if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                self.weights[kind] = 0.8 * self.weights[kind] + 0.2 * 0.1
                self.size = max(c['lns_min'], int(self.size * 0.9))
                continue
            obj = s.ObjectiveValue()
            delta = obj - self.cur_obj
            t = self.temperature()
            score = 0.1
            if delta < -1e-9 or self.rng.random() < math.exp(-max(delta, 0.0) / max(t, 1e-6)):
                vals = read_vals(built, s.Value)
                self.cur, self.cur_obj = vals, obj
                self.stats['accepted'] += 1
                score = 1.0
                if delta < -1e-9:
                    score = 2.0
                    self.stats['improved'] += 1
                if c['record'](obj, f'alns {kind}'):
                    score = 4.0
                    self.stats['new_best'] += 1
                c['out'].put((obj, vals))
            self.weights[kind] = 0.8 * self.weights[kind] + 0.2 * score
            if status == cp_model.OPTIMAL and delta >= -1e-9:
                self.size = min(c['lns_max'], self.size + 2)
            elif status != cp_model.OPTIMAL:
                self.size = max(c['lns_min'], self.size - 2)


def schedule_hints_vals(built, vals):
    out = []
    for cid, sv in built.session_vars.items():
        v = vals.get(cid)
        pairs = [(sv.present, 1 if v else 0)]
        if v is not None:
            pairs += [(sv.start, v[0]), (sv.duration, v[1])]
            if sv.provider is not None and v[2] is not None:
                pairs.append((sv.provider, v[2]))
            pairs += [(att, 1 if pid in v[3] else 0) for pid, att in attendance(sv).items()]
        for var, val in pairs:
            i = var.Index()
            out.append((i, val) if i >= 0 else (-i - 1, 1 - val))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('out')
    ap.add_argument('--seconds', type=float, default=7200)
    ap.add_argument('--cores', type=int, default=256)
    for k in ('cpsat_threads', 'workers', 'walkers', 'alns_workers', 'cg_procs', 'gen_procs', 'master_workers',
              'tier_workers'):
        ap.add_argument('--' + k.replace('_', '-'), type=int, default=None)
    ap.add_argument('--master-seconds', type=float, default=10)
    ap.add_argument('--variants', type=int, default=12)
    ap.add_argument('--noisy-masters', type=int, default=3)
    ap.add_argument('--noise', type=float, default=0.05)
    ap.add_argument('--lns-seconds', type=float, default=10)
    ap.add_argument('--lns-size', type=int, default=20)
    ap.add_argument('--lns-min', type=int, default=6)
    ap.add_argument('--lns-max', type=int, default=60)
    ap.add_argument('--t-start', type=float, default=30)
    ap.add_argument('--t-end', type=float, default=1)
    ap.add_argument('--restart-every', type=float, default=300)
    ap.add_argument('--patience', type=float, default=120)
    ap.add_argument('--stall', type=float, default=600)
    ap.add_argument('--elites', type=int, default=8)
    ap.add_argument('--no-cg', action='store_true')
    ap.add_argument('--no-alns', action='store_true')
    ap.add_argument('--cpsat-billable-step', action='store_true')
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--target', type=float, default=None)
    ap.add_argument('--stop-at-target', action='store_true')
    a = ap.parse_args()
    split = split_cores(a.cores)
    for k, v in split.items():
        if getattr(a, k) is None:
            setattr(a, k, v)
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    shutil.copyfile(a.input, os.path.join(a.out, 'input.json'))
    t0 = time.monotonic()
    deadline = t0 + a.seconds
    rng = random.Random(a.seed)
    logf = open(os.path.join(a.out, 'progress.log'), 'a')
    lock = threading.Lock()

    def say(msg):
        line = f'{time.monotonic() - t0:8.1f}s {msg}'
        with lock:
            print(line, flush=True)
            logf.write(line + '\n')
            logf.flush()

    say(f'config {vars(a)}')
    inst = load_instance(a.input)
    fm = full_model(inst)
    anchor = {'v': evaluate_schedule(inst, fm, {}, workers=8)[1]}
    say(f'empty-schedule anchor {anchor["v"]}')
    trace: list = []
    state = {'best_obj': math.inf, 'best_t': time.monotonic(), 'hit': None, 'stop': False, 'cg_bound': None}

    def record(obj, src):
        t = time.monotonic() - t0
        with lock:
            if obj >= state['best_obj'] - 1e-9:
                return False
            state['best_obj'] = obj
            state['best_t'] = time.monotonic()
            trace.append((t, obj, src))
            if a.target is not None and state['hit'] is None and obj <= a.target:
                state['hit'] = t
                if a.stop_at_target:
                    state['stop'] = True
        say(f'{src}: objective {obj}')
        return True

    billable_search = None if a.cpsat_billable_step else path_billable_step(inst, a.tier_workers, a.seed, say)
    built, solver, final_obj, proven, _, locks, capped = presolve_tiers(
        inst, a.seconds, workers=a.tier_workers, billable_search=billable_search)
    built.model.Minimize(final_obj)
    base_proto = built.model.Proto()
    locked = full_model(inst, built, final_obj)
    say(f'tiers done, proven={proven}, locks {locks}')

    gen.INST = inst
    B.INST = inst
    procs = mp.get_context('fork').Pool(a.gen_procs)
    price_procs = mp.get_context('fork').Pool(a.cg_procs) if not a.no_cg else None

    threads: list[CpThread] = []

    def on_solution(th, obj):
        record(obj, f'cpsat t{th.idx}')

    for i in range(a.cpsat_threads):
        threads.append(CpThread(i, built, base_proto, solver.parameters, a.workers, a.seed * 1000 + i,
                                t0, deadline, on_solution))

    pool: dict = {k: [] for k in inst.by_pd}
    seen: set = set()
    all_paths: list = []
    elites: list = []
    path_best = {'obj': math.inf, 'pw': None}

    def add(p):
        if p is None or p.signature in seen:
            return False
        seen.add(p.signature)
        key_pool = pool[p.key]
        key_pool.append(p)
        del key_pool[:-POOL_PER_KEY]
        all_paths.append(p)
        return True

    def z_obj(pw):
        if anchor['v'] is None:
            return math.inf
        return anchor['v'] - sum(p.z for p in pw.values()) + week_cost(inst, pw, capped)

    def add_elite(obj, pw):
        with lock:
            if any(abs(o - obj) < 1e-9 for o, _ in elites):
                return
            elites.append((obj, pw))
            elites.sort(key=lambda e: e[0])
            del elites[a.elites:]

    def global_best():
        best = None
        for th in threads:
            with th.lock:
                o, v = th.latest
            if v is not None and (best is None or o < best[0]):
                best = (o, v)
        with lock:
            o, pw = path_best['obj'], path_best['pw']
        if pw is not None and (best is None or o < best[0]):
            best = (o, vals_of_pathways(inst, pw))
        w = walker_best.get('v')
        if w is not None and (best is None or w[0] < best[0]):
            best = w
        return best

    walker_best: dict = {}
    alns_out: queue.Queue = queue.Queue()

    def walker_record(obj, src):
        return record(obj, src)

    ctx = {'seed': a.seed, 't0': t0, 'seconds': a.seconds, 'deadline': deadline, 'state': state, 'built': built,
           'inst': inst, 'nb': Neighbourhoods(inst), 'base_proto': base_proto, 'global_best': global_best,
           'alns_workers': a.alns_workers, 'lns_seconds': a.lns_seconds, 'lns_size': a.lns_size,
           'lns_min': a.lns_min, 'lns_max': a.lns_max, 't_start': a.t_start, 't_end': a.t_end,
           'record': walker_record, 'out': alns_out}
    walkers = [] if a.no_alns else [Walker(i, ctx) for i in range(a.walkers)]

    cg_out: list = []

    def cg_loop():
        lp = None
        it = 0
        while not state['stop'] and time.monotonic() < deadline - 5:
            with lock:
                inc = path_best['pw']
            if inc is None:
                time.sleep(2)
                continue
            if lp is not None and len(lp.cols) > MAX_LP_COLUMNS:
                lp = None
                gc.collect()
            if lp is None:
                lp = B.MasterLP(inst, inc, locks=False)
                for k in inst.by_pd:
                    lp.add(make_pathway(inst, k, (), 'empty'))
                for p in (q for key_pool in pool.values() for q in key_pool[-LP_REBUILD_PER_KEY:]):
                    lp.add(p)
            n = len(all_paths)
            for p in all_paths[:n]:
                lp.add(p)
            del all_paths[:n]
            try:
                z_lp, duals = lp.solve()
            except RuntimeError as e:
                say(f'pricing: {e}')
                time.sleep(5)
                continue
            jobs = [(k, duals, 10.0, it) for k in sorted(inst.by_pd)]
            gain, added = 0.0, 0
            for key, lb, path, status, sub_empty in price_procs.imap_unordered(B.price, jobs, chunksize=1):
                gain += max(0.0, sub_empty - lb - duals[('conv', key)])
                if path is not None:
                    rc = path.z - duals[('conv', key)] - sum(duals.get(r, 0.0) * c for r, c in B.columns(path))
                    if rc > 1e-6 and lp.add(path):
                        cg_out.append(path)
                        added += 1
            bound = anchor['v'] - (z_lp + gain)
            if state['cg_bound'] is None or bound > state['cg_bound']:
                state['cg_bound'] = bound
            it += 1
            say(f'pricing {it}: LP {anchor['v'] - z_lp:.2f} bound {state["cg_bound"]:.2f} (+{added} pathways, LP {len(lp.cols)})')
            state['cg_iters'] = it

    masters_pool = ThreadPoolExecutor(max_workers=16)
    for th in threads:
        th.start()
    for w in walkers:
        w.thread.start()
    cg_thread = None
    if price_procs is not None:
        cg_thread = threading.Thread(target=cg_loop, daemon=True)
        cg_thread.start()

    for k in inst.by_pd:
        add(make_pathway(inst, k, (), 'empty'))
    days = sorted({d for _, d in inst.by_pd})
    regions = [(f'day {d}', {k for k in inst.by_pd if k[1] == d}) for d in days]
    regions += [(f'days {d1}+{d2}', {k for k in inst.by_pd if k[1] in (d1, d2)}) for d1, d2 in zip(days, days[1:])]
    taken = [math.inf] * len(threads)
    incumbent, cur = None, math.inf
    rounds = masters = master_wins = merges = restarts = perturbs = relinks = 0
    checks: list = []
    last_perturb = time.monotonic()

    def adopt(pw, obj, src):
        nonlocal incumbent, cur
        for p in pw.values():
            add(p)
        add_elite(obj, pw)
        with lock:
            if obj < path_best['obj'] - 1e-9:
                path_best['obj'], path_best['pw'] = obj, pw
        if obj < cur - 1e-9:
            incumbent, cur = pw, obj

    def harvest():
        for i, th in enumerate(threads):
            with th.lock:
                obj, vals = th.latest
            if vals is None or obj >= taken[i]:
                continue
            taken[i] = obj
            pw = solution_to_pathways(inst, vals, 'cpsat')
            z = sum(p.z for p in pw.values())
            if anchor['v'] is None:
                rescored = evaluate_schedule(inst, locked, pw, workers=8)[1]
                if rescored is None:
                    continue
                anchor['v'] = rescored + z - week_cost(inst, pw, capped)
                say(f'anchor from cpsat t{i}: {anchor["v"]} (its schedule rescored {rescored}, reported {obj})')
            elif abs(z_obj(pw) - obj) > 1e-6:
                say(f'decomposition gap cpsat t{i}: production {obj} vs pathways {z_obj(pw)}')
            adopt(pw, z_obj(pw), 'cpsat')
        got = []
        while True:
            try:
                got.append(alns_out.get_nowait())
            except queue.Empty:
                break
        got.sort(key=lambda g: g[0])
        for obj, vals in got[:4]:
            pw = solution_to_pathways(inst, vals, 'alns')
            zo = z_obj(pw)
            adopt(pw, zo, 'alns')
            if walker_best.get('v') is None or zo < walker_best['v'][0]:
                walker_best['v'] = (zo, vals)
        n = len(cg_out)
        for p in cg_out[:n]:
            add(p)
        del cg_out[:n]

    def meets_locks(pw):
        return meets_capped_floor(capped, pw) and all(lock_value(inst, lock, pw) <= lock.bound for lock in locks)

    def checked(pw, obj, label):
        st, vobj, _ = evaluate_schedule(inst, locked, pw, seconds=30, workers=8)
        ok = vobj is not None and abs(vobj - obj) < 1e-6
        checks.append((time.monotonic() - t0, obj, st, ok))
        if not ok:
            say(f'check: {label} schedule {obj} rejected, production model says {st} {vobj}')
            pickle.dump(pw, open(os.path.join(a.out, f'rejected-{len(checks)}.pkl'), 'wb'))
        return ok

    coupling = unsupported_coupling(inst)
    if final_obj is not built.weighted_objective and capped is None:
        coupling = 'an unproven presolve tier that production keeps minimising'
    if coupling is not None:
        say(f'masters off: the master does not model {coupling}')

    while time.monotonic() < deadline - 3 and not state['stop']:
        harvest()
        if incumbent is None:
            time.sleep(0.5)
            continue
        if coupling is not None:
            time.sleep(1)
            continue
        if not inst.by_pd.keys() <= incumbent.keys():
            if not state.get('masters_off'):
                state['masters_off'] = True
                say(f'incumbent not representable as pathways ({len(inst.by_pd.keys() - incumbent.keys())} '
                    f'patient-days missing): masters off, continuing with cpsat + alns only')
            time.sleep(1)
            continue
        seed = a.seed * 100000 + rounds
        jobs = [(k, incumbent, a.variants, seed) for k in sorted(inst.by_pd)]
        for lst in procs.imap_unordered(gen.generate_for_key, jobs, chunksize=1):
            for p in lst:
                add(p)
        harvest()
        if time.monotonic() > deadline - 3 or state['stop']:
            break
        secs = min(a.master_seconds, max(1, deadline - time.monotonic() - 2))
        base, base_obj = incumbent, cur
        noisy = set(rng.sample(range(len(regions)), min(a.noisy_masters, len(regions))))
        futs = [(name, masters_pool.submit(solve_master, inst, base, pool, reg, secs, a.master_workers, seed + j,
                                           None, a.noise if j in noisy else 0.0, locks, capped))
                for j, (name, reg) in enumerate(regions)]
        relink = None
        with lock:
            el = list(elites)
        if len(el) >= 3:
            ia, ib, ic = rng.sample(range(len(el)), 3)
            ra, pa = el[ia]
            sub = {k: [p for p in (el[ib][1].get(k), el[ic][1].get(k)) if p is not None] for k in inst.by_pd}
            relink = (ra, pa, masters_pool.submit(solve_master, inst, pa, sub, set(inst.by_pd), secs * 2,
                                                  a.master_workers, seed, None, 0.0, locks, capped))
        wins = []
        for name, f in futs:
            chosen, _ = f.result()
            masters += 1
            if chosen is None:
                continue
            cand = dict(base)
            cand.update(chosen)
            obj = z_obj(cand)
            if obj < base_obj - 1e-9:
                wins.append((obj, name, chosen))
        wins.sort(key=lambda w: w[0])
        merged, mobj, names = base, base_obj, []
        for obj, name, chosen in wins:
            trial = dict(merged)
            trial.update(chosen)
            tobj = z_obj(trial)
            if tobj >= mobj - 1e-9 or not meets_locks(trial):
                continue
            if not checked(trial, tobj, ' & '.join([*names, name])):
                continue
            merged, mobj = trial, tobj
            names.append(name)
        if relink is not None:
            ra, pa, f = relink
            chosen, _ = f.result()
            if chosen is not None:
                cand = dict(pa)
                cand.update(chosen)
                robj = z_obj(cand)
                if robj < min(mobj, ra) - 1e-9 and meets_locks(cand) and checked(cand, robj, 'crossover'):
                    relinks += 1
                    add_elite(robj, cand)
                    if robj < mobj:
                        merged, mobj, names = cand, robj, ['crossover']
        harvest()
        if mobj < cur - 1e-9:
            master_wins += 1
            merges += len(names) > 1
            incumbent, cur = merged, mobj
            add_elite(mobj, merged)
            with lock:
                if mobj < path_best['obj'] - 1e-9:
                    path_best['obj'], path_best['pw'] = mobj, merged
            record(mobj, 'master ' + ' & '.join(names))
            state['last_master'] = (mobj, merged)
        now = time.monotonic()
        with lock:
            best_obj = state['best_obj']
            el = list(elites)
        gb = global_best()
        for th in threads:
            if gb is None or th.run_best <= best_obj + 1e-9:
                continue
            if now - th.last_restart < a.restart_every or now - th.last_improve < a.patience:
                continue
            if th.idx % 2 == 0 or len(el) < 2:
                src_obj, hints = gb[0], schedule_hints_vals(built, gb[1])
            else:
                src_obj, pw = el[1 + (th.idx // 2 + restarts) % (len(el) - 1)]
                hints = schedule_hints(built, pw)
            th.last_restart = now
            th.request_restart(hints)
            restarts += 1
            say(f'cpsat t{th.idx}: restart from {src_obj} (its run best {th.run_best})')
        if now - state['best_t'] > a.stall and now - last_perturb > a.stall and len(el) > 1:
            last_perturb = now
            perturbs += 1
            o, pw = el[rng.randrange(1, len(el))]
            incumbent, cur = pw, o
            say(f'stall: PATH continues from elite {o}')
        rounds += 1
        ws = Counter()
        for w in walkers:
            ws.update(w.stats)
        say(f'round {rounds}: pool {len(seen)}, masters {masters} ({master_wins} improved, {merges} merged, '
            f'{relinks} crossovers), alns {dict(ws)}, current {cur}, best {state["best_obj"]}, '
            f'bound {state["cg_bound"]}')

    state['stop'] = True
    for th in threads:
        th.halt()
    for th in threads:
        th.thread.join(timeout=30)
    for w in walkers:
        w.thread.join(timeout=30)
    if cg_thread is not None:
        cg_thread.join(timeout=60)
    procs.terminate()
    if price_procs is not None:
        price_procs.terminate()
    masters_pool.shutdown(wait=False, cancel_futures=True)
    harvest()
    ws = Counter()
    for w in walkers:
        ws.update(w.stats)
    bounds = [th.bound for th in threads if th.bound is not None]
    result = {'method': 'path', 'pool': len(seen), 'rounds': rounds, 'masters': masters, 'master_wins': master_wins,
              'merges': merges, 'crossovers': relinks, 'restarts': restarts, 'perturbs': perturbs,
              'alns': dict(ws), 'alns_weights': [w.weights for w in walkers], 'checks': checks,
              'rejected': sum(not ok for *_, ok in checks), 'config': vars(a), 'elapsed': time.monotonic() - t0,
              'trace': trace, 'final': state['best_obj'], 'time_to_target': state['hit'],
              'cpsat_runs': [th.runs for th in threads], 'cpsat_bounds': bounds,
              'cpsat_bound': max(bounds) if bounds else None, 'cg_bound': state['cg_bound'],
              'cg_iters': state.get('cg_iters', 0)}
    cands = []
    with lock:
        if path_best['pw'] is not None:
            cands.append((path_best['obj'], 'path', sessions_from_pathways(path_best['pw'])))
    for th in threads:
        with th.lock:
            o, v = th.latest
        if v is not None:
            cands.append((o, f'cpsat t{th.idx}', sessions_from_vals(inst, v)))
    if walker_best.get('v') is not None:
        cands.append((walker_best['v'][0], 'alns', sessions_from_vals(inst, walker_best['v'][1])))
    if cands:
        obj, src, sessions = min(cands, key=lambda c: c[0])
        lbs = [b for b in (result['cpsat_bound'], result['cg_bound']) if b is not None]
        check = export_schedule(inst, sessions, a.out, obj,
                                meta={'method': 'path', 'source': src, 'run_best_bound': max(lbs) if lbs else None})
        result['saved'] = {'objective': obj, 'source': src, **check}
        say(f'saved best schedule ({src}, {obj}): {check}')
    json.dump(result, open(os.path.join(a.out, 'result.json'), 'w'), indent=1)
    pickle.dump({'pool': {p.signature: p for key_pool in pool.values() for p in key_pool}},
                open(os.path.join(a.out, 'pool.pkl'), 'wb'))
    say(f'done: final {result["final"]}, time_to_target {result["time_to_target"]}, bound {result["cg_bound"]}')


if __name__ == '__main__':
    main()
