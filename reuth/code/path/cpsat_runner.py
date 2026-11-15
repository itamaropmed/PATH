"""CP-SAT baseline on one Reuth input: production's lexicographic tiers, then K independent copies of the
production weighted phase (different seeds, `--workers` cores each); the result is the best of the K.
K=1 with all cores is the production solve on a bigger machine. Also provides CpThread, the restartable
production weighted phase that the PATH runner uses.

Writes <out>/input.json, result.json, progress.log, schedule.json, output.json (production's response
builder) and feasibility.json. Objective = production objective (lower is better).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import threading
import time

from ortools.sat.python import cp_model

from path.core import load_instance
from path.export import export_schedule, sessions_from_vals
from path.prod import evaluate_schedule, full_model, presolve_tiers


def schedule_hints(built, incumbent: dict) -> list[tuple[int, int]]:
    chosen = {s.cand_id: s for p in incumbent.values() for s in p.sessions}
    hints = []
    for cid, sv in built.session_vars.items():
        s = chosen.get(cid)
        hints.append((sv.present, 1 if s else 0))
        if s is None:
            continue
        hints.append((sv.start, s.start))
        hints.append((sv.duration, s.duration))
        if sv.provider is not None and s.provider is not None:
            hints.append((sv.provider, built.sched.providers[s.provider].index))
        for pid, att in sv.required_attendance.items():
            hints.append((att, 1 if pid in s.attendees else 0))
    out = []
    for var, val in hints:
        i = var.Index()
        out.append((i, val) if i >= 0 else (-i - 1, 1 - val))
    return out


class CpThread:
    """One copy of the production weighted phase, restartable from a hinted schedule."""

    def __init__(self, idx, built, base_proto, base_params, workers, seed, t0, deadline, on_solution):
        self.idx = idx
        self.built = built
        self.base_proto = base_proto
        self.solver = cp_model.CpSolver()
        self.solver.parameters.copy_from(base_params)
        self.solver.parameters.num_search_workers = workers
        self.solver.parameters.random_seed = seed
        self.t0 = t0
        self.deadline = deadline
        self.on_solution = on_solution
        self.lock = threading.Lock()
        self.pending: list | None = None
        self.stop = False
        self.run_best = float('inf')
        self.last_improve = time.monotonic()
        self.last_restart = time.monotonic()
        self.runs = 0
        self.latest = (float('inf'), None)
        self.bound = None
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self.thread.start()

    def request_restart(self, hints):
        with self.lock:
            self.pending = hints
        self.solver.StopSearch()

    def halt(self):
        self.stop = True
        self.solver.StopSearch()

    def _model(self, hints):
        m = cp_model.CpModel()
        m.Proto().copy_from(self.base_proto)
        if hints is not None:
            h = m.Proto().solution_hint
            h.vars.clear()
            h.values.clear()
            h.vars.extend(i for i, _ in hints)
            h.values.extend(v for _, v in hints)
        return m

    def _loop(self):
        hints = None
        while not self.stop and time.monotonic() < self.deadline - 1:
            m = self._model(hints)
            self.solver.parameters.max_time_in_seconds = max(1.0, self.deadline - time.monotonic())
            cb = _Callback(self)
            self.solver.Solve(m, cb)
            self.runs += 1
            try:
                b = self.solver.BestObjectiveBound()
                self.bound = b if self.bound is None else max(self.bound, b)
            except Exception:
                pass
            with self.lock:
                hints, self.pending = self.pending, None
            if hints is None:
                break
            self.run_best = float('inf')
            self.last_improve = self.last_restart = time.monotonic()


class _Callback(cp_model.CpSolverSolutionCallback):
    def __init__(self, th: CpThread):
        super().__init__()
        self.th = th

    def on_solution_callback(self):
        th = self.th
        obj = self.ObjectiveValue()
        if obj < th.run_best - 1e-9:
            th.run_best = obj
            th.last_improve = time.monotonic()
        vals = {}
        for cid, sv in th.built.session_vars.items():
            if self.Value(sv.present):
                vals[cid] = (self.Value(sv.start), self.Value(sv.duration),
                             self.Value(sv.provider) if sv.provider is not None else None,
                             tuple(sorted(pid for pid, x in sv.required_attendance.items() if self.Value(x))))
        with th.lock:
            if obj < th.latest[0]:
                th.latest = (obj, vals)
        th.on_solution(th, obj)
        if th.stop:
            self.StopSearch()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('out')
    ap.add_argument('--method', choices=['cpsat'], default='cpsat')
    ap.add_argument('--seconds', type=float, default=7200)
    ap.add_argument('--cpsat-threads', type=int, default=8)
    ap.add_argument('--workers', type=int, default=16, help='cores per CP-SAT thread (and for the tiers)')
    ap.add_argument('--tier-workers', type=int, default=None)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--target', type=float, default=None)
    ap.add_argument('--stop-at-target', action='store_true')
    a = ap.parse_args()
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    shutil.copyfile(a.input, os.path.join(a.out, 'input.json'))
    t0 = time.monotonic()
    deadline = t0 + a.seconds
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
    trace: list[tuple[float, float, str]] = []
    state = {'best_obj': float('inf'), 'best': None, 'best_t': time.monotonic(), 'hit': None, 'stop': False}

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

    built, solver, final_obj, proven, _ = presolve_tiers(inst, a.seconds, workers=a.tier_workers or a.workers)
    built.model.Minimize(final_obj)
    base_proto = built.model.Proto()
    say(f'tiers done, proven={proven}; {a.cpsat_threads} CP-SAT threads x {a.workers} workers')

    threads: list[CpThread] = []

    def on_solution(th, obj):
        record(obj, f'cpsat t{th.idx}')
        if state['stop']:
            for t in threads:
                t.halt()

    for i in range(a.cpsat_threads):
        threads.append(CpThread(i, built, base_proto, solver.parameters, a.workers, a.seed * 1000 + i,
                                t0, deadline, on_solution))
    for th in threads:
        th.start()

    result: dict = {}
    best_candidates: list = []
    if a.method == 'cpsat':
        while any(th.thread.is_alive() for th in threads) and not state['stop']:
            time.sleep(2)
        for th in threads:
            th.halt()
            th.thread.join(timeout=30)
        result = {'method': 'cpsat', 'bounds': [th.bound for th in threads]}

    for th in threads:
        with th.lock:
            obj, vals = th.latest
        if vals is not None:
            best_candidates.append((obj, f'cpsat t{th.idx}', sessions_from_vals(inst, vals)))
    bounds = [th.bound for th in threads if th.bound is not None]
    result.update({'config': vars(a), 'elapsed': time.monotonic() - t0, 'trace': trace, 'final': state['best_obj'],
                   'time_to_target': state['hit'], 'cpsat_runs': [th.runs for th in threads],
                   'cpsat_bounds': bounds, 'cpsat_bound': max(bounds) if bounds else None})
    if best_candidates:
        obj, src, sessions = min(best_candidates, key=lambda c: c[0])
        check = export_schedule(inst, sessions, a.out, obj,
                                meta={'method': a.method, 'source': src, 'run_best_bound': result['cpsat_bound']})
        result['saved'] = {'objective': obj, 'source': src, **check}
        say(f'saved best schedule ({src}, {obj}): {check}')
    json.dump(result, open(os.path.join(a.out, 'result.json'), 'w'), indent=1)
    say(f'done: final {result["final"]}, time_to_target {result["time_to_target"]}')


if __name__ == '__main__':
    main()
