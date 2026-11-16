"""PATH-BL: asynchronous large-neighbourhood search + pathway generation + hypergraph masters, on production's
Beit Loewenstein model.

Workers run three kinds of jobs on the latest incumbent:
  lns     free a set of patient-days, re-solve them in production's full model (path.lns.solve); the result's
          patient-day pathways go to the pool
  gen     generate pathway variants for a sample of patient-days of one region (path.gen: fit, relax, ban, drop)
  master  PATH's hypergraph master over a region (one day or two adjacent days, path.master.solve_master) with the
          region's pathway pool, the incumbent outside it fixed, and the billable-days floor as a lock; optional
          objective noise for diversity
Every result is grafted onto the CURRENT incumbent: its patient-days replace the incumbent's, the touched patients'
weeks are re-scored exactly (path.week), the coupling rows are checked (path.coupling), and the graft is kept if it
improves. Elite schedules are kept; after a stall the search restarts from a random elite (the best is never lost).
The incumbent is re-checked in the full production model once a minute.

Phases, as production: (1) maximise billable days, (2) production's weighted objective with billable days held.

Usage: python -m path.pathbl INPUT SCHEDULE_JSON|none OUT_DIR [--seconds 7200] [--procs 15] ...
"""

from __future__ import annotations

import argparse
import itertools
import json
import multiprocessing as mp
import os
import queue
import random
import time
from collections import Counter, defaultdict, deque

from rehabilitation_allocation.rehab_cpsat.model.objective import PRIORITY_TIER_SCALE

import path.gen as gen
from path.core import Session, make_pathway
from path.coupling import Coupling
from path.lns import Neighbourhoods, W, capped_days, init_worker, read_vals, solve, write_schedule
from path.master import CappedBillable, Lock, solve_master
from path.week import group_constant, make_column, patients

POOL_PER_KEY = 40


def init(input_path: str, workers: int = 1, local_branch: int = 0) -> None:
    init_worker(input_path, workers)
    W['local_branch'] = local_branch
    gen.INST = W['inst']


def pathways_of(vals: dict, keys) -> dict:
    inst = W['inst']
    out = {}
    for key in keys:
        sessions = tuple(Session(c.id, *vals[c.id]) for c in inst.by_pd[key] if c.id in vals)
        p = make_pathway(inst, key, sessions, 'lns')
        if p is not None:
            out[key] = p
    return out


def job(args):
    """Run one job in a worker; return (kind, free keys, result tuple or None, pathways for the pool)."""
    kind = args[0]
    if kind == 'lns':
        _, vals, free, floors, seconds, seed, mode = args
        r = solve((vals, free, floors, seconds, seed, mode))
        paths = list(pathways_of(r[1], free).values()) if r is not None else []
        return kind, free, r, paths
    if kind == 'global':
        _, vals, floors, seconds, seed, gmode = args
        r = solve((vals, frozenset(W['inst'].by_pd), floors, seconds, seed, gmode))
        paths = []
        for sol in [*W.get('harvest', []), *([r[1]] if r is not None else [])]:
            paths += pathways_of(sol, W['inst'].by_pd).values()
        return kind, frozenset(), r, paths
    if kind == 'gen':
        _, vals, keys, variants, seed = args
        incumbent = pathways_of(vals, W['inst'].by_pd)
        paths = []
        for key in keys:
            paths += gen.generate_for_key((key, incumbent, variants, seed))
        return kind, frozenset(), None, paths
    _, vals, pool, region, seconds, seed, noise, billable_floor, capped_floor = args
    inst = W['inst']
    incumbent = pathways_of(vals, inst.by_pd)
    if set(incumbent) != set(inst.by_pd):
        return kind, frozenset(region), None, []
    n = len(W['lits'])
    lock = Lock(None, ('billable_days',), PRIORITY_TIER_SCALE * (n - billable_floor), n)
    chosen, _info = solve_master(inst, incumbent, pool, set(region), seconds, W.get('workers', 1), seed=seed,
                                 noise=noise, locks=(lock,),
                                 capped=CappedBillable(W['caps'], capped_floor, {}) if W['caps'] else None)
    if chosen is None:
        return kind, frozenset(region), None, []
    new_vals = {cid: v for cid, v in vals.items() if (inst.cands[cid].patient_id, inst.cands[cid].day) not in region}
    for p in chosen.values():
        for s in p.sessions:
            new_vals[s.cand_id] = (s.start, s.duration, s.provider, s.attendees)
    return kind, frozenset(region), (None, new_vals, None, None), []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule')
    ap.add_argument('out')
    ap.add_argument('--seconds', type=float, default=7200)
    ap.add_argument('--procs', type=int, default=15)
    ap.add_argument('--workers', type=int, default=1)
    ap.add_argument('--step-seconds', type=float, default=15)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--scale', type=float, default=2.0)
    ap.add_argument('--init-seconds', type=float, default=120)
    ap.add_argument('--init-workers', type=int, default=16)
    ap.add_argument('--billable-seconds', type=float, default=900)
    ap.add_argument('--billable-stall', type=float, default=120)
    ap.add_argument('--max-grow', type=float, default=2.5)
    ap.add_argument('--async-global-workers', type=int, default=0,
                    help='run whole-model CP-SAT continuously in its own process with this many workers, alongside PATH')
    ap.add_argument('--recombine', type=int, default=1, help='after each whole-model result, master every day region')
    ap.add_argument('--billable-global-seconds', type=float, default=0, help='whole-model billable search in phase 1')
    ap.add_argument('--billable-global-every', type=float, default=600)
    ap.add_argument('--global-seconds', type=float, default=900, help='first whole-model CP-SAT polish after billable')
    ap.add_argument('--global-repeat-seconds', type=float, default=300)
    ap.add_argument('--global-every', type=float, default=1200, help='seconds between whole-model polishes')
    ap.add_argument('--cluster-share', type=float, default=0.0, help='share of masters over a provider cluster, all week')
    ap.add_argument('--cluster-patients', type=int, default=10)
    ap.add_argument('--master-share', type=float, default=0.45, help='share of jobs that are masters (phase 2)')
    ap.add_argument('--gen-share', type=float, default=0.2, help='share of jobs that generate pathways (phase 2)')
    ap.add_argument('--master-seconds', type=float, default=20)
    ap.add_argument('--gen-keys', type=int, default=12)
    ap.add_argument('--gen-variants', type=int, default=3)
    ap.add_argument('--noise', type=float, default=0.02)
    ap.add_argument('--capped-seconds', type=float, default=900, help="schedule 'capped': capped-days search limit")
    ap.add_argument('--capped-stall', type=float, default=240)
    ap.add_argument('--total-seconds', type=float, default=180, help="schedule 'capped': all-billable-days search")
    ap.add_argument('--total-stall', type=float, default=60)
    ap.add_argument('--rrt', type=float, default=0.0, help='record-to-record threshold at the start of the weighted phase')
    ap.add_argument('--tabu-seconds', type=float, default=0, help='masters leave days changed this recently fixed')
    ap.add_argument('--local-branch', type=int, default=0,
                    help='weighted whole-model searches may change at most this many session choices')
    ap.add_argument('--billable-every', type=int, default=0,
                    help='every Nth weighted whole-model search maximises billable days; more days are adopted')
    ap.add_argument('--capped-bonus-every', type=int, default=0, help='every Nth weighted whole-model search rewards capped days')
    ap.add_argument('--restart-window', type=float, default=50, help='restart only from elites this close to the best')
    ap.add_argument('--stall', type=float, default=300, help='seconds without gain before restarting from an elite')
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

    say(f'config {vars(a)}')
    init(a.input)
    inst = W['inst']
    gc = group_constant(inst)
    coupling = Coupling(inst)
    rng = random.Random(a.seed)
    hoods = Neighbourhoods(inst, rng)
    base_size = dict(hoods.size)
    days = sorted({d for _, d in inst.by_pd})
    regions = [frozenset(k for k in inst.by_pd if k[1] == d) for d in days]
    regions += [frozenset(k for k in inst.by_pd if k[1] in (d1, d2)) for d1, d2 in zip(days, days[1:])]
    if a.schedule == 'capped':
        from path.capped_start import capped_start
        W['workers'] = a.init_workers
        vals, *_ = capped_start(a.capped_seconds, a.capped_stall, a.total_seconds, a.total_stall, a.seed, say)
        W['workers'] = 1
    elif a.schedule == 'none':
        W['workers'] = a.init_workers
        budget, r = a.init_seconds, None
        while r is None:
            r = solve(({}, frozenset(inst.by_pd), (0, {}), budget, a.seed, 'billable'))
            if r is None:
                say(f'no schedule found in {budget:.0f}s; retrying with {2 * budget:.0f}s')
                budget *= 2
        W['workers'] = 1
        vals = r[1]
        say(f'initial full solve ({budget:.0f}s): billable {r[2]}')
    else:
        vals = read_vals(a.schedule)

    def week_of(p, v):
        return make_column(inst, p, [Session(cid, *x) for cid, x in v.items() if inst.cands[cid].patient_id == p], 'pathbl')

    cols = {p: week_of(p, vals) for p in patients(inst)}

    def capped_of(cs):
        return capped_days({p: c.billable_days for p, c in cs.items()})

    def score_of(cs, mode):
        if mode == 'billable':
            return -((len(W['lits']) + 1) * capped_of(cs) + sum(c.billable_days for c in cs.values()))
        return sum(c.cost for c in cs.values()) - gc

    mode = 'billable' if a.billable_seconds > 0 else 'weighted'
    phase_start = last_gain = time.monotonic()
    current = score_of(cols, mode)
    best = (score_of(cols, 'weighted'), dict(vals), dict(cols)) if mode == 'weighted' else None
    elites: list = []
    say(f'start [{mode}]: objective {score_of(cols, "weighted")}, billable {sum(c.billable_days for c in cols.values())}, '
        f'capped {capped_of(cols)}')

    results: queue.Queue = queue.Queue()
    workers_pool = mp.get_context('fork').Pool(a.procs, initializer=init, initargs=(a.input, a.workers))
    global_pool = (mp.get_context('fork').Pool(1, initializer=init,
                                               initargs=(a.input, a.async_global_workers, a.local_branch))
                   if a.async_global_workers else None)
    global_job: dict = {}
    recombine_queue: list = []
    pool: dict = defaultdict(list)
    seen: set = set()
    in_flight = 0
    grow = 1.0
    recent: deque = deque(maxlen=max(a.procs, 10))
    stats = Counter()
    accepted = 0
    last_check = time.monotonic()
    trace = []
    region_turn = 0
    pending: dict = {}
    next_global, global_seconds = ((time.monotonic(), a.global_seconds) if mode == 'weighted'
                                   else (time.monotonic(), a.billable_global_seconds))
    tokens = itertools.count()

    def add_paths(paths):
        for p in paths:
            if p is None or p.signature in seen:
                continue
            seen.add(p.signature)
            lst = pool[p.key]
            lst.append(p)
            del lst[:-POOL_PER_KEY]

    def submit():
        nonlocal in_flight, region_turn
        floors = (sum(c.billable_days for c in cols.values()), {}, capped_of(cols))
        hoods.short = [p for p, c in cols.items() if c.billable_days < W['caps'].get(p, 0)]
        u = rng.random()
        if mode == 'weighted' and (recombine_queue or u < a.master_share):
            cluster = not recombine_queue and rng.random() < a.cluster_share
            if recombine_queue:
                region = untabu(recombine_queue.pop())
            elif cluster:
                region = provider_cluster()
            else:
                region = untabu(regions[region_turn % len(regions)])
                region_turn += 1
            sub = {k: list(pool.get(k, ())) for k in region}
            noise = a.noise if rng.random() < 0.5 else 0.0
            args = ('master', dict(vals), sub, region, a.master_seconds, rng.randrange(1 << 30), noise, floors[0],
                    floors[2])
            base = (current, floors[0], 'cluster') if cluster else (current, floors[0])
        elif mode == 'weighted' and u < a.master_share + a.gen_share:
            region = sorted(regions[rng.randrange(len(days))])
            short = set(hoods.short)
            weights = [1.0 + hot[k] + (3.0 if k[0] in short else 0.0) for k in region]
            keys = set()
            while len(keys) < min(a.gen_keys, len(region)):
                keys.add(rng.choices(region, weights=weights)[0])
            keys = sorted(keys)
            args = ('gen', dict(vals), keys, a.gen_variants, rng.randrange(1 << 30))
            base = (current, floors[0])
        else:
            hoods.size = {k: max(1, int(round(v * a.scale * grow))) for k, v in base_size.items()}
            kind_free = hoods.pick({p: c.cost for p, c in cols.items()})
            args = ('lns', dict(vals), kind_free[1], floors, a.step_seconds, rng.randrange(1 << 30), mode)
            base = (current, floors[0], kind_free[0])
        tag = base[2] if len(base) > 2 else args[0]
        token = next(tokens)
        pending[token] = time.monotonic()
        workers_pool.apply_async(job, (args,), callback=lambda r, b=base, t=tag, m=mode, k=token: results.put((k, t, m, b, r)),
                                 error_callback=lambda e, b=base, t=tag, m=mode, k=token: results.put(
                                     (k, t, m, b, ('error', frozenset(), None, [str(e)]))))
        in_flight += 1

    def expire_lost_jobs():
        nonlocal in_flight
        limit = 4 * max(a.step_seconds, a.master_seconds) + 120
        for token, started in list(pending.items()):
            if time.monotonic() - started > limit:
                del pending[token]
                in_flight -= 1
                stats['lost-jobs'] += 1

    def provider_cluster():
        """Every day of up to ``cluster_patients`` patients linked through the providers who treat them."""
        by_provider = defaultdict(set)
        for cid, v in vals.items():
            if v[2] is not None:
                by_provider[v[2]].add(inst.cands[cid].patient_id)
        frontier = [rng.choice(sorted(by_provider))]
        chosen: set = set()
        while frontier and len(chosen) < a.cluster_patients:
            members = sorted(by_provider[frontier.pop()] - chosen)
            rng.shuffle(members)
            for patient in members[:a.cluster_patients - len(chosen)]:
                chosen.add(patient)
                frontier.extend(pr for pr, ps in by_provider.items() if patient in ps)
            rng.shuffle(frontier)
        return frozenset(k for k in inst.by_pd if k[0] in chosen)

    def run_global(seconds):
        """CP-SAT on the whole production model from the incumbent, all floors held; keep the result if it is better.
        In the billable phase it maximises capped then total billable days, otherwise the weighted objective."""
        nonlocal vals, cols, current, best, last_gain, accepted
        floors = (sum(c.billable_days for c in cols.values()), {}, capped_of(cols))
        W['workers'] = a.init_workers
        r = solve((vals, frozenset(inst.by_pd), floors, seconds, rng.randrange(1 << 30),
                   'global' if mode == 'weighted' else 'global_billable'))
        W['workers'] = 1
        new_cols = {p: week_of(p, r[1]) for p in patients(inst)} if r is not None else None
        if new_cols is None or any(c is None for c in new_cols.values()):
            say(f'global {mode} ({seconds:.0f}s): no usable schedule ({W.get("last_status")})')
            return
        score = score_of(new_cols, mode)
        bad = coupling.violations(new_cols.values())
        stats[(mode, 'global', score < current - 1e-6)] += 1
        if score < current - 1e-6 and not bad:
            gain = current - score
            vals, cols, current = dict(r[1]), new_cols, score
            accepted += 1
            last_gain = time.monotonic()
            obj = score_of(cols, 'weighted')
            trace.append((time.monotonic() - t0, obj, sum(c.billable_days for c in cols.values()), 'global'))
            if mode == 'weighted':
                if obj < best[0] - 1e-6:
                    best = (obj, dict(vals), dict(cols))
                elites.append((obj, dict(vals), dict(cols)))
                elites.sort(key=lambda e: e[0])
                del elites[8:]
            write_schedule(vals, os.path.join(a.out, 'schedule.json'))
            add_paths(pathways_of(vals, inst.by_pd).values())
            say(f'[{mode}] objective {obj}, billable {sum(c.billable_days for c in cols.values())} capped '
                f'{capped_of(cols)}  (global {seconds:.0f}s, -{gain:.0f})')
        else:
            say(f'global {mode} ({seconds:.0f}s): {score} vs current {current}' + (f', coupling {bad[:2]}' if bad else ''))

    hot: Counter = Counter()
    global_turn = [0]

    tabu: dict = {}

    def untabu(region):
        """The region without keys an accepted move changed in the last ``tabu_seconds`` (kept if too few remain)."""
        if a.tabu_seconds <= 0:
            return region
        now_ = time.monotonic()
        free = frozenset(k for k in region if tabu.get(k, 0) < now_)
        return free if len(free) >= 0.5 * len(region) else region

    def mark_tabu(old_vals, new_vals, keys):
        if a.tabu_seconds <= 0:
            return
        until = time.monotonic() + a.tabu_seconds
        changed = {(inst.cands[c].patient_id, inst.cands[c].day) for c in set(old_vals) ^ set(new_vals)}
        changed |= {(inst.cands[c].patient_id, inst.cands[c].day) for c in set(old_vals) & set(new_vals)
                    if old_vals[c] != new_vals[c]}
        for k in changed & set(keys):
            tabu[k] = until

    def acceptable(score):
        """Improving moves always; in the weighted phase also record-to-record moves within a threshold of the best that
        shrinks to zero over the run."""
        if score < current - 1e-6:
            return True
        if mode != 'weighted' or a.rrt <= 0 or best is None or abs(score - current) < 1e-6:
            return False
        threshold = a.rrt * max(0.0, 1.0 - (time.monotonic() - t0) / a.seconds)
        return score < best[0] + threshold

    def submit_global():
        nonlocal global_seconds
        seconds = global_seconds if global_seconds > 0 else (a.global_seconds if mode == 'weighted'
                                                              else a.billable_global_seconds)
        if seconds <= 0:
            return
        floors = (sum(c.billable_days for c in cols.values()), {}, capped_of(cols))
        token = next(tokens)
        global_job.update(token=token, start=time.monotonic(), seconds=seconds)
        global_turn[0] += 1
        if mode != 'weighted':
            gmode = 'global_billable'
        else:
            if a.billable_every and global_turn[0] % a.billable_every == 0:
                gmode = 'global_billable'
            elif a.capped_bonus_every and global_turn[0] % a.capped_bonus_every == (1 % a.capped_bonus_every if a.billable_every else 0):
                gmode = 'global_capped'
            else:
                gmode = 'global'
        global_pool.apply_async(job, (('global', dict(vals), floors, seconds, rng.randrange(1 << 30), gmode),),
                                callback=lambda r, k=token, m=mode: results.put((k, 'global', m, None, r)),
                                error_callback=lambda e, k=token, m=mode: results.put(
                                    (k, 'global', m, None, ('global', frozenset(), None, [])))) 
        global_seconds = a.global_repeat_seconds if mode == 'weighted' else a.billable_global_seconds

    def take_global(job_mode, r, paths):
        """A whole-model result: adopt it when better than the (moved) incumbent; either way its pathways join the pool
        and every day region is re-mastered over incumbent + result pathways (recombination)."""
        nonlocal vals, cols, current, best, last_gain, accepted
        add_paths(paths)
        if r is None or job_mode != mode:
            say(f'global {job_mode}: {"no schedule (" + str(W.get("last_status")) + ")" if r is None else "stale mode"}')
            return
        new_cols = {p: week_of(p, r[1]) for p in patients(inst)}
        if any(c is None for c in new_cols.values()):
            return
        ok_floors = (sum(c.billable_days for c in new_cols.values()) >= sum(c.billable_days for c in cols.values())
                     and capped_of(new_cols) >= capped_of(cols))
        score = score_of(new_cols, mode)
        new_total = sum(c.billable_days for c in new_cols.values())
        old_total = sum(c.billable_days for c in cols.values())
        more_capped = ((capped_of(new_cols) > capped_of(cols) and new_total >= old_total)
                       or (capped_of(new_cols) >= capped_of(cols) and new_total > old_total))
        better = ok_floors and (score < current - 1e-6 or more_capped)
        bad = coupling.violations(new_cols.values()) if better else []
        stats[(mode, 'global', better and not bad)] += 1
        if better and not bad:
            gain = current - score
            vals, cols, current = dict(r[1]), new_cols, score
            accepted += 1
            last_gain = time.monotonic()
            obj = score_of(cols, 'weighted')
            trace.append((time.monotonic() - t0, obj, sum(c.billable_days for c in cols.values()), 'global'))
            if mode == 'weighted':
                if more_capped:
                    best = (obj, dict(vals), dict(cols))
                    elites[:] = []
                elif obj < best[0] - 1e-6:
                    best = (obj, dict(vals), dict(cols))
                elites.append((obj, dict(vals), dict(cols)))
                elites.sort(key=lambda e: e[0])
                del elites[8:]
            write_schedule(vals, os.path.join(a.out, 'schedule.json'))
            say(f'[{mode}] objective {obj}, billable {sum(c.billable_days for c in cols.values())} capped '
                f'{capped_of(cols)}  (async global{" +capped" if more_capped else ""}, {-gain:+.0f})')
        else:
            say(f'global {mode}: {score_of(new_cols, "weighted")} (billable {sum(c.billable_days for c in new_cols.values())}'
                f' capped {capped_of(new_cols)}) vs current {score_of(cols, "weighted")}; recombining')
        if mode == 'weighted' and a.recombine:
            recombine_queue[:] = list(regions)

    def graft(free, new_part):
        new_vals = {cid: v for cid, v in vals.items() if (inst.cands[cid].patient_id, inst.cands[cid].day) not in free}
        new_vals.update({cid: v for cid, v in new_part.items() if (inst.cands[cid].patient_id, inst.cands[cid].day) in free})
        new_cols = dict(cols)
        for p in {p for p, _ in free}:
            col = week_of(p, new_vals)
            if col is None:
                return None, None
            new_cols[p] = col
        return new_vals, new_cols

    while time.monotonic() - t0 < a.seconds:
        now = time.monotonic()
        if mode == 'billable' and (now - phase_start > a.billable_seconds or now - last_gain > a.billable_stall):
            mode = 'weighted'
            current = score_of(cols, mode)
            best = (current, dict(vals), dict(cols))
            grow, last_gain = 1.0, now
            next_global, global_seconds = now, a.global_seconds
            say(f'billable phase done: billable {sum(c.billable_days for c in cols.values())}, capped {capped_of(cols)}; '
                f'objective {current}')
        if mode == 'weighted' and now - last_gain > a.stall and elites:
            good = [e for e in elites if e[0] <= best[0] + a.restart_window] or elites[:1]
            obj_e, vals_e, cols_e = good[rng.randrange(len(good))]
            vals, cols, current, last_gain = dict(vals_e), dict(cols_e), obj_e, now
            stats['restarts'] += 1
            say(f'stall: continue from elite {obj_e} (best {best[0]})')
        expire_lost_jobs()
        if global_pool is not None:
            if global_job and time.monotonic() - global_job['start'] > global_job['seconds'] + 600:
                stats['lost-global'] += 1
                global_job.clear()
            if not global_job:
                submit_global()
        global_due = global_pool is None and global_seconds > 0 and now >= next_global
        if global_due and in_flight == 0:
            run_global(global_seconds)
            if mode == 'weighted':
                next_global, global_seconds = time.monotonic() + a.global_every, a.global_repeat_seconds
            else:
                next_global, global_seconds = time.monotonic() + a.billable_global_every, a.billable_global_seconds
            continue
        while not global_due and in_flight < a.procs:
            submit()
        try:
            token, tag, job_mode, base, (kind, free, r, paths) = results.get(timeout=30)
        except queue.Empty:
            expire_lost_jobs()
            continue
        if kind == 'global':
            if global_job.get('token') == token:
                global_job.clear()
                take_global(job_mode, r, paths)
            continue
        if pending.pop(token, None) is None:
            continue
        in_flight -= 1
        if kind == 'error':
            stats[('error', tag)] += 1
            if stats[('error', tag)] <= 3:
                say(f'job error ({tag}): {paths[0][:300]}')
            continue
        add_paths(paths)
        gain = 0.0
        outcome = 'none' if r is None else 'stale-mode' if job_mode != mode else None
        if r is not None and job_mode == mode:
            useful = kind == 'master' or job_mode == 'billable' or r[0] < base[0] - 1e-6
            outcome = 'no-own-gain'
            if useful:
                new_vals, new_cols = graft(free, r[1])
                outcome = 'invalid-week'
                if new_cols is not None and sum(c.billable_days for c in new_cols.values()) >= sum(
                        c.billable_days for c in cols.values()) and capped_of(new_cols) >= capped_of(cols):
                    score = score_of(new_cols, mode)
                    ok = acceptable(score)
                    bad = coupling.violations(new_cols.values()) if ok else []
                    outcome = 'not-better' if not ok else 'coupling' if bad else 'accepted'
                    if outcome == 'coupling' and stats[('coupling-logged', tag)] < 3:
                        stats[('coupling-logged', tag)] += 1
                        say(f'{tag} graft breaks coupling: {bad[:3]}')
                    if ok and not bad:
                        gain = max(0.0, current - score)
                        for k in free:
                            hot[k] += 1
                        if kind == 'master':
                            mark_tabu(vals, new_vals, free)
                        vals, cols, current = new_vals, new_cols, score
                        accepted += 1
                        last_gain = time.monotonic()
                        obj = score_of(cols, 'weighted')
                        bill = f'{sum(c.billable_days for c in cols.values())} capped {capped_of(cols)}'
                        trace.append((time.monotonic() - t0, obj, bill, tag))
                        if mode == 'weighted':
                            if obj < best[0] - 1e-6:
                                best = (obj, dict(vals), dict(cols))
                                write_schedule(vals, os.path.join(a.out, 'schedule.json'))
                            elites.append((obj, dict(vals), dict(cols)))
                            add_paths(pathways_of(vals, inst.by_pd).values())
                            elites.sort(key=lambda e: e[0])
                            del elites[8:]
                        else:
                            write_schedule(vals, os.path.join(a.out, 'schedule.json'))
                        say(f'[{mode}] objective {obj}, billable {bill}  ({tag}, -{gain:.0f}; size x{grow:.2f}; '
                            f'pool {len(seen)})')
        if tag in hoods.weights:
            hoods.reward(tag, gain)
            own = r is not None and ((r[2] > base[1]) if job_mode == 'billable' else (r[0] is not None and r[0] < base[0] - 1e-6))
            recent.append(bool(own))
            if len(recent) == recent.maxlen:
                rate = sum(recent) / len(recent)
                grow = min(grow * 1.1, a.max_grow) if rate < 0.05 else max(grow / 1.05, 0.5) if rate > 0.4 else grow
        stats[(job_mode, tag, gain > 0)] += 1
        stats[('outcome', tag, outcome)] += 1
        if time.monotonic() - last_check > 60:
            last_check = time.monotonic()
            check = solve((vals, frozenset(), (0, {}), 120, 0))
            obj = score_of(cols, 'weighted')
            if check is None or abs(check[0] - obj) > 1e-6:
                say(f'FULL-MODEL CHECK: full model {check and check[0]} vs columns {obj}')
            say(f'status: current {obj}, best {best[0] if best else "-"}, accepted {accepted}, pool {len(seen)}, '
                + ' '.join(f'{k[1]}:{n}' for k, n in sorted(stats.items(), key=str) if isinstance(k, tuple) and len(k) == 3 and k[2]))
    workers_pool.terminate()
    if global_pool is not None:
        global_pool.terminate()
    final = best if best is not None else (score_of(cols, 'weighted'), vals, cols)
    write_schedule(final[1], os.path.join(a.out, 'schedule.json'))
    json.dump({'objective': final[0], 'billable': sum(c.billable_days for c in final[2].values()),
               'capped_billable': capped_of(final[2]),
               'accepted': accepted, 'elapsed': time.monotonic() - t0, 'trace': trace, 'pool': len(seen),
               'stats': {':'.join(map(str, k)) if isinstance(k, tuple) else k: n for k, n in stats.items()}},
              open(os.path.join(a.out, 'result.json'), 'w'), indent=1)
    say(f'done: objective {final[0]}, billable {sum(c.billable_days for c in final[2].values())}, '
        f'capped {capped_of(final[2])}, accepted {accepted}')


if __name__ == '__main__':
    main()
