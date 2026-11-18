"""PATH_Benchmarks unified runner (v2): one job = (benchmark set, method, seed) over every instance of the set.

Methods
  path      PATH, frozen configuration (single mode: path_v3 FROZEN = PATH v4; multi mode: path_mm FROZEN_MM,
            optionally overridden by PB_CFG["path_mm"] = configuration chosen on the development split)
  hartmann  Hartmann's best published GA, paper settings
              single mode: SAGA (Hartmann 2002): regret-based biased sampling LFT/LST 50/50, two-point
                           crossover, mutation 0.05, ranking selection, no anti-clone mechanism;
                           POP 40 x GEN 25 at 1k, POP 90 x GEN 55 at 5k (paper); POP at 50k from the dev split
              multi mode : Hartmann (1997/2001) MM-GA: POP 50 x GEN 30 per island, deterministic selection,
                           single-pass multi-mode left shift without inheritance; new islands until the
                           budget is used (paper's time-limit scheme) or 2 long islands (dev split decides)
  cpsat     OR-Tools CP-SAT, exact model, 1 worker; warm start = best priority-rule schedule as hint
            and as horizon (its schedules counted); time limit = remaining budget / instance SGS rate
  sa        Bouleimen & Lecocq (2003) simulated annealing (single mode: as published; multi mode:
            dev-tuned variant from the MMLIB study)
  gnn       GNN priority policy, PPO-trained on the development split only (multi mode: fine-tuned on
            the multi-mode dev split); forward pass charged at the SGS rate
  human     best of five priority rules (LFT, LST, MSLK, MTS, GRPW), one schedule each (deterministic)
Protocols: Kolisch-Hartmann schedule budgets (default 1000, 5000, 50000) and equal wall-clock time
(budget token 't<sec>', e.g. t1,t5: every method gets the same seconds per instance on one core;
the single-mode SA kernel, which has no clock, gets seconds x instance SGS rate schedules).
Convergence: every run stores its best-so-far trace [schedules, makespan(, seconds, bound)].
usage: run_bench.py <set> <method> <seed> <out.jsonl> [budgets]
env: PB_CFG (json file with method configurations), PB_LIMIT, PB_ONLY (comma list of instance names), NPROC
"""
import os
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import sys, json, time, math
import numpy as np
from multiprocessing import Pool

SM_SETS = {"j30": "PSPLIB/j30sm", "j60": "PSPLIB/j60sm", "j90": "PSPLIB/j90sm", "j120": "PSPLIB/j120sm"}
MM_SETS = {"mmlib50": "mmlib50", "mmlib100": "mmlib100", "mmlibplus": "mmlibplus"}
HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_CFG = {
    "hartmann_sm": {"1000": dict(pop=40, init="lftlst", dedup=False),
                    "5000": dict(pop=90, init="lftlst", dedup=False),
                    "50000": dict(pop=90, init="lftlst", dedup=False)},
    "hartmann_mm": {"1000": dict(pop=50, islands=2, restart=1500),
                    "5000": dict(pop=50, islands=2, restart=1500),
                    "50000": dict(pop=50, islands=2, restart=1500)},
    "sa_mm": dict(improve=True, alpha=0.95, p0=0.2),
    "cpsat_warm": True,
    "cpsat_params": {},
    "cpsat_ws": "rules",
    "path_sm": {},
    "path_mm": {},
}


def load_cfg():
    c = json.loads(json.dumps(DEFAULT_CFG))
    p = os.environ.get("PB_CFG")
    if p:
        for k, v in json.load(open(p)).items():
            if isinstance(v, dict) and isinstance(c.get(k), dict):
                c[k].update(v)
            else:
                c[k] = v
    return c


CFG = load_cfg()


def files_of(setname):
    from bench_data import sm_files, mm_files
    if setname in SM_SETS:
        d = SM_SETS[setname]
        fs = sm_files(d)
        if not fs:   # PSPLIB .sm format
            from bench_data import DATA
            p = f"{DATA}/{d}"
            fs = [(f"{p}/{f}", f.rsplit(".", 1)[0]) for f in sorted(os.listdir(p)) if f.endswith((".sm", ".rcp"))]
        return fs
    return mm_files(MM_SETS[setname])


def parse_sm(f, nm):
    """PSPLIB .sm file = PSPLIB multi-mode format with one mode per activity."""
    from bench_data import parse_mm, SMInst
    I = parse_mm(f, nm)
    assert int(np.max(I.nm)) == 1
    return SMInst(nm, [int(x) for x in I.durm[:, 0]], [[int(x) for x in row] for row in I.rreq[:, 0, :]],
                  [int(x) for x in I.rcap], [list(map(int, s)) for s in I.succ])


def human_sm(inst):
    """Best of LFT/LST/MSLK/MTS/GRPW (one serial-SGS pass each). Returns ms, rule, schedule, #schedules."""
    import heapq
    from core import serial_sgs, makespan, topo_order
    n = inst.n
    reach = [set() for _ in range(n)]
    for a in reversed(topo_order(n, inst.pred)):
        for b in inst.succ[a]:
            reach[a] |= reach[b] | {b}
    rules = {"LFT": inst.lf, "LST": inst.ls, "MSLK": inst.ls - inst.es,
             "MTS": -np.array([len(r) for r in reach]),
             "GRPW": -np.array([inst.dur[a] + sum(inst.dur[b] for b in inst.succ[a]) for a in range(n)])}
    best = None
    for nm, pr in rules.items():
        indeg = [len(p) for p in inst.pred]
        h = [(float(pr[a]), a) for a in range(n) if indeg[a] == 0]
        heapq.heapify(h); out = []
        while h:
            _, a = heapq.heappop(h); out.append(a)
            for b in inst.succ[a]:
                indeg[b] -= 1
                if indeg[b] == 0:
                    heapq.heappush(h, (float(pr[b]), b))
        st = serial_sgs(np.array(out, np.int32), inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
        ms = int(makespan(st, inst.dur))
        if best is None or ms < best[0]:
            best = (ms, nm, st)
    return best[0], best[1], best[2], len(rules)


def pad_inst(inst, R=4):
    """GNN features need 4 resource columns (trained width); pad with empty resources."""
    from bench_data import SMInst
    if inst.R >= R:
        return inst
    req = np.concatenate([inst.req, np.zeros((inst.n, R - inst.R), np.int32)], 1)
    cap = np.concatenate([inst.cap, np.ones(R - inst.R, np.int32)])
    return SMInst(inst.name, inst.dur, req, cap, inst.succ)


_nets = {}


def net(kind):
    if kind not in _nets:
        from baselines import GNNNumpy
        _nets[kind] = GNNNumpy(os.path.join(HERE, "gnn_policy.npz" if kind == "sm" else "gnn_policy_mm.npz"))
    return _nets[kind]


def _cp_callback(t0):
    from ortools.sat.python import cp_model

    class CB(cp_model.CpSolverSolutionCallback):
        def __init__(self):
            super().__init__(); self.tr = []

        def on_solution_callback(self):
            self.tr.append((round(time.time() - t0, 4), int(round(self.ObjectiveValue())),
                            int(math.ceil(self.BestObjectiveBound() - 1e-6))))
    return CB()


def cpsat_sm(inst, tl, seed, hint=None, ub=None):
    from ortools.sat.python import cp_model
    t0 = time.time()
    n = inst.n; H = int(inst.T if ub is None else ub)
    m = cp_model.CpModel()
    es = getattr(inst, "es", np.zeros(n, int))
    S = [m.NewIntVar(int(es[a]), H, f"s{a}") for a in range(n)]
    for a in range(n):
        for b in inst.succ[a]:
            m.Add(S[b] >= S[a] + int(inst.dur[a]))
    for r in range(inst.R):
        iv, dm = [], []
        for a in range(n):
            q, d = int(inst.req[a, r]), int(inst.dur[a])
            if q > 0 and d > 0:
                iv.append(m.NewFixedSizeIntervalVar(S[a], d, "")); dm.append(q)
        if iv:
            m.AddCumulative(iv, dm, int(inst.cap[r]))
    m.Minimize(S[n - 1])
    if hint is not None:
        for a in range(n):
            m.AddHint(S[a], int(hint[a]))
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = max(0.001, tl - (time.time() - t0))
    s.parameters.num_workers = 1
    s.parameters.random_seed = int(seed)
    for _k, _v in CFG.get("cpsat_params", {}).items():
        setattr(s.parameters, _k, _v)
    cb = _cp_callback(t0)
    r = s.Solve(m, cb)
    ok = r in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    st = np.array([s.Value(v) for v in S], np.int32) if ok else None
    return dict(status=s.StatusName(r), ms=int(s.Value(S[n - 1])) if ok else None,
                lb=int(math.ceil(s.BestObjectiveBound() - 1e-6)) if ok else None, st=st, tr=cb.tr,
                t=time.time() - t0)


def cpsat_mm(I, tl, seed, hint=None, ub=None):
    from ortools.sat.python import cp_model
    from mm_core import cp_model_mm
    t0 = time.time()
    m, S, X, C = cp_model_mm(I, ub=ub, hint=hint)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = max(0.001, tl - (time.time() - t0))
    s.parameters.num_workers = 1
    s.parameters.random_seed = int(seed)
    for _k, _v in CFG.get("cpsat_params", {}).items():
        setattr(s.parameters, _k, _v)
    cb = _cp_callback(t0)
    r = s.Solve(m, cb)
    ok = r in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    st = md = None
    if ok:
        st = np.array([s.Value(v) for v in S], np.int32)
        md = np.array([next(k for k in range(I.nm[a]) if s.Value(X[a][k])) for a in range(I.n)], np.int32)
    return dict(status=s.StatusName(r), ms=int(s.Value(C)) if ok else None,
                lb=int(math.ceil(s.BestObjectiveBound() - 1e-6)) if ok else (-1 if r == cp_model.INFEASIBLE else None),
                st=st, md=md, tr=cb.tr, t=time.time() - t0)


MZN = os.path.expanduser("~/PATH_Benchmarks/tools/MiniZincIDE-2.9.4-bundle-linux-x86_64/bin/minizinc")


def chuffed_sm(inst, tl, seed, ub, total_wall=False):
    """Returns dict(ms, st, tr=[(t, ms)], status, t). tl in seconds."""
    import subprocess, tempfile
    t0 = time.time()
    n = inst.n
    data = dict(n=n, R=int(inst.R), cap=[int(x) for x in inst.cap], d=[int(x) for x in inst.dur],
                rr=[[int(x) for x in row] for row in inst.req], suc=[{"set": [b + 1 for b in inst.succ[a]]} for a in range(n)],
                es=[int(x) for x in inst.es], H=int(ub))
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(data, fh); dpath = fh.name
    ms_lim = max(1, int(tl * 1000))
    cmd = [MZN, "--solver", "chuffed", "-f", "-a", "--json-stream", "--output-time", "-r", str(int(seed)),
           ("--time-limit" if total_wall else "--solver-time-limit"), str(ms_lim),
           os.path.join(HERE, "mzn", "rcpsp.mzn"), dpath]
    tr, best, status = [], None, "UNKNOWN"
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=tl + 60)
        for line in p.stdout.splitlines():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("type") == "solution":
                out = m.get("output", {})
                txt = out.get("default") or out.get("raw") or ""
                try:
                    st = np.array(json.loads(txt.strip().splitlines()[0])["s"], np.int32)
                except Exception:
                    continue
                v = int(st[n - 1])
                tr.append((round(m.get("time", 0) / 1000.0, 4), v))
                best = (v, st)
                status = "FEASIBLE"
            elif m.get("type") == "status":
                status = m.get("status", status)
    finally:
        os.unlink(dpath)
    return dict(ms=None if best is None else best[0], st=None if best is None else best[1], tr=tr,
                status=status, t=time.time() - t0)


def chuffed_mm(I, tl, seed, ub, total_wall=False):
    import subprocess, tempfile
    t0 = time.time()
    n, M = I.n, int(I.durm.shape[1])
    R, K = int(I.rreq.shape[2]), int(I.nreq.shape[2]) if I.nreq.ndim == 3 else 0
    nreq = I.nreq if K else np.zeros((n, M, 1), np.int64)
    data = dict(n=n, M=M, R=R, K=max(K, 1), nm=[int(x) for x in I.nm],
                dur=[[int(I.durm[a, m]) if m < I.nm[a] else 0 for m in range(M)] for a in range(n)],
                rr=[[[int(I.rreq[a, m, r]) if m < I.nm[a] else 0 for r in range(R)] for m in range(M)] for a in range(n)],
                nr=[[[int(nreq[a, m, k]) if m < I.nm[a] else 0 for k in range(max(K, 1))] for m in range(M)] for a in range(n)],
                rcap=[int(x) for x in I.rcap], ncap=[int(x) for x in I.ncap] if K else [10 ** 6],
                suc=[{"set": [b + 1 for b in I.succ[a]]} for a in range(n)], es=[int(x) for x in I.es], H=int(ub))
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(data, fh); dpath = fh.name
    cmd = [MZN, "--solver", "chuffed", "-f", "-a", "--json-stream", "--output-time", "-r", str(int(seed)),
           ("--time-limit" if total_wall else "--solver-time-limit"), str(max(1, int(tl * 1000))),
           os.path.join(HERE, "mzn", "mrcpsp.mzn"), dpath]
    tr, best, status = [], None, "UNKNOWN"
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=tl + 90)
        for line in p.stdout.splitlines():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("type") == "solution":
                out = m.get("output", {})
                txt = out.get("default") or out.get("raw") or ""
                try:
                    o = json.loads(txt.strip().splitlines()[0])
                    st = np.array(o["s"], np.int32); md = np.array(o["md"], np.int32) - 1
                except Exception:
                    continue
                v = int(st[n - 1]); tr.append((round(m.get("time", 0) / 1000.0, 4), v)); best = (v, st, md)
                status = "FEASIBLE"
            elif m.get("type") == "status":
                status = m.get("status", status)
    finally:
        os.unlink(dpath)
    return dict(ms=None if best is None else best[0], st=None if best is None else best[1],
                md=None if best is None else best[2], tr=tr, status=status, t=time.time() - t0)


# ---- fine-grained PATH convergence: record every GA improvement inside PATH, with the schedule
# count read from PATH's own Budget (offset at call time + GA-internal count). Search unchanged.
class _Hold:
    bud = None
    fine = []


def _install_path_trace():
    import path_v3, path_mm
    if getattr(path_v3, "_pb_traced", False):
        return

    class TBudget(path_v3.Budget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k); _Hold.bud = self; _Hold.fine = []
    path_v3.Budget = TBudget; path_mm.Budget = TBudget

    def wrap(orig):
        def w(*a, **k):
            tr = []; off = _Hold.bud.used if _Hold.bud is not None else 0
            res = orig(*a, trace=tr, **k)
            t0 = _Hold.bud.t0 if _Hold.bud is not None else 0
            _Hold.fine += [(off + c, ms, t - t0) for c, ms, t in tr]
            return res
        return w
    path_v3.saga = wrap(path_v3.saga); path_mm.mm_ga = wrap(path_mm.mm_ga)
    if hasattr(path_mm, "mm_ga_h"):
        path_mm.mm_ga_h = wrap(path_mm.mm_ga_h)
    path_v3._pb_traced = True


def _merge_trace(hist):
    pts = [(int(round(u)), int(v), round(float(t), 4)) for u, v, t in _Hold.fine]
    pts += [(int(u), int(v), float(t)) for t, v, u in hist]
    out = []
    for u, v, t in sorted(pts):
        if v < 10 ** 9 and (not out or v < out[-1][1]):
            out.append([u, v, t])
    return out


def _tr2(tr0, t0=None):
    """(units, ms[, abs time]) -> [units, ms, seconds]"""
    return [[int(x[0]), int(x[1]), round(x[2] - t0, 4) if (t0 is not None and len(x) > 2) else None] for x in tr0]


def _secs(B):
    return float(str(B)[1:]) if str(B).startswith("t") else None


def job(a):
    try:
        return _job(a)
    except Exception as e:
        import traceback
        return dict(name=a[2], seed=a[4], error=repr(e), tb=traceback.format_exc()[-1500:])


def _job(a):
    setname, f, nm, method, seed, budgets = a
    out = dict(set=setname, name=nm, method=method, seed=seed)
    if setname in SM_SETS:
        return _job_sm(out, f, nm, method, seed, budgets)
    return _job_mm(out, f, nm, method, seed, budgets)


def _job_sm(out, f, nm, method, seed, budgets):
    from path_v3 import run, energy_lb, measure_rate, FROZEN
    from saga import saga
    from baselines import sa_bl, gnn_run_np
    from core import check_feasible
    inst = parse_sm(f, nm)
    lb = max(inst.lb0, energy_lb(inst))
    rate = measure_rate(inst)
    out.update(lb0=int(inst.lb0), lbE=int(lb), rate=round(rate))
    if method == "human":
        ms, rule, st, k = human_sm(inst)
        assert check_feasible(inst, st)
        out["rule"] = rule
        for B in budgets:
            out[f"ms_{B}"] = ms; out[f"lb_{B}"] = None; out[f"t_{B}"] = 0.0; out[f"trace_{B}"] = [[k, ms, None]]
        return out
    for B in budgets:
        t0 = time.time(); mlb = None
        T = _secs(B); dl = t0 + T if T else None; BB = 10 ** 9 if T else B
        if method == "path":
            _install_path_trace()
            ps_ = CFG["path_sm"]
            if any(k in ps_ for k in ("1000", "5000", "50000", "time")):     # per-budget configuration
                ps_ = ps_.get("time" if T else str(B), ps_.get("50000", {}))
            cfg = dict(FROZEN, **ps_)
            if T:
                r = run(inst, T=T, seed=seed, cfg=cfg)
            else:
                r = run(inst, B=B, seed=seed, cfg=cfg); assert r["units"] <= B
            ms, mlb = r["ms"], r["lb"]
            tr = _merge_trace(r["hist"])
            out[f"masters_{B}"] = r["masters"]
        elif method == "hartmann":
            hc = CFG["hartmann_sm"]["50000" if T else str(B)]
            tr0 = []
            st, ms, c, _ = saga(inst, BB, seed=seed, stop_at=lb, trace=tr0, deadline=dl, **hc)
            assert c <= BB and check_feasible(inst, st)
            ms = int(ms); tr = _tr2(tr0, t0)
        elif method == "sa":
            tr0 = []
            Bsa = int(T * rate) if T else B          # numba kernel: time limit as SGS-rate equivalent
            st, ms, c = sa_bl(inst, Bsa, seed, lb, trace=tr0)
            assert c <= Bsa and check_feasible(inst, st)
            tr = _tr2(tr0)
        elif method == "gnn":
            tr0 = []
            st, ms, c = gnn_run_np(net("sm"), pad_inst(inst), BB, seed, lb, rate, trace=tr0, deadline=dl)
            assert c <= BB and check_feasible(inst, st)
            tr = _tr2(tr0)
        elif method == "chuffed":
            hms, _, hst, used = human_sm(inst)
            tl = max(0.0, dl - time.time()) if T else max(0.0, B - used) / rate
            r = chuffed_sm(inst, tl, seed, hms, total_wall=bool(T)) if tl > 0.001 else dict(ms=None, st=None, tr=[], status="NO_TIME")
            ms = hms if r["ms"] is None or r["ms"] > hms else r["ms"]
            if r["st"] is not None:
                assert check_feasible(inst, r["st"]) and r["ms"] == int((r["st"] + inst.dur).max())
            out[f"status_{B}"] = r["status"]
            mlb = ms if r["status"] == "OPTIMAL_SOLUTION" else None
            tr = [[used, int(hms), 0.0]] + [[used + round(t * rate), v, t] for t, v in r["tr"]]
        elif method == "cpsat":
            hint = ub = None; used = 0
            if CFG["cpsat_warm"]:
                hms, _, hst, used = human_sm(inst)
                hint, ub = hst, hms
                ws = CFG.get("cpsat_ws", "rules")
                if isinstance(ws, dict):
                    ws = ws.get("time" if T else str(B), "rules")
                if str(ws).startswith("ga:"):
                    fr_, _, ck = str(ws)[3:].partition("@")
                    fr = float(fr_)
                    hc = dict(CFG["hartmann_sm"][ck or ("50000" if T else str(B))])
                    if T:
                        gst, gms, gc, _ = saga(inst, 10 ** 9, seed=seed, stop_at=lb, deadline=t0 + fr * T, **hc)
                    else:
                        gst, gms, gc, _ = saga(inst, max(1, int(fr * B) - used), seed=seed, stop_at=lb, **hc)
                    used += gc
                    if int(gms) < hms:
                        hint, ub = gst, int(gms)
            tl = max(0.0, dl - time.time()) if T else max(0.0, B - used) / rate
            r = cpsat_sm(inst, tl, seed, hint=hint, ub=ub)
            ms, mlb = r["ms"], r["lb"]
            if ms is None and hint is not None:        # CP-SAT had no time: the warm start is the answer
                ms = int(ub)
                out[f"status_{B}"] = "WARM_START_ONLY"
            else:
                out[f"status_{B}"] = r["status"]
            if r["st"] is not None:
                assert check_feasible(inst, r["st"]) and r["ms"] == int((r["st"] + inst.dur).max())
            tr = ([[used, int(ub), 0.0, None]] if hint is not None else []) + \
                 [[used + round(t * rate), v, t, b] for t, v, b in r["tr"]]
        out[f"ms_{B}"] = ms; out[f"lb_{B}"] = mlb
        out[f"t_{B}"] = round(time.time() - t0, 3); out[f"trace_{B}"] = tr
    return out


def _job_mm(out, f, nm, method, seed, budgets):
    from bench_data import parse_mm, reduce_modes
    from mm_core import MMCtx, mm_rate, mm_sa, mm_gnn, mm_human
    from hartmann_mm import mm_ga_h
    import path_mm
    I, _ = reduce_modes(parse_mm(f, nm))
    if I is None:
        out["infeasible"] = True; return out
    try:
        ctx = MMCtx(I)
    except AssertionError:
        out["infeasible"] = True; return out
    rate = mm_rate(ctx)
    out.update(lb0=int(I.lb0), rate=round(rate))

    def feas(b):
        return b is not None and b[0] <= ctx.Tub
    if method == "human":
        b, c = mm_human(ctx, 5)
        ms = b[3] if feas(b) else None
        if ms is not None:
            assert ctx.feasible(b[1], b[2])
        out["rule"] = b[4]
        for B in budgets:
            out[f"ms_{B}"] = ms; out[f"lb_{B}"] = None; out[f"t_{B}"] = 0.0
            out[f"trace_{B}"] = [[c, ms, None]] if ms is not None else []
        return out
    for B in budgets:
        t0 = time.time(); mlb = None
        T = _secs(B); dl = t0 + T if T else None; BB = 10 ** 9 if T else B
        if method == "path":
            _install_path_trace()
            pm = CFG["path_mm"]
            if any(k in pm for k in ("1000", "5000", "50000", "time")):     # per-budget configuration
                pm = pm.get("time" if T else str(B), pm.get("50000", {}))
            cfg = dict(path_mm.FROZEN_MM, **pm)
            r = path_mm.run(I, BB, seed=seed, cfg=cfg, wall=T)
            if not T:
                assert r["units"] <= B
            ms, mlb = r["ms"], r["lb"]
            if ms >= 10 ** 9:
                ms = None
            tr = _merge_trace(r["hist"])
            out[f"masters_{B}"] = r["masters"]
        elif method == "hartmann":
            hc = CFG["hartmann_mm"]["50000" if T else str(B)]
            tr0 = []
            b, c = mm_ga_h(ctx, BB, seed=seed, trace=tr0, deadline=dl, **hc)
            assert c <= BB
            ms = b[3] if b[4] == 0 else None
            if ms is not None:
                assert ctx.feasible(b[1], b[2])
            tr = _tr2(tr0, t0)
        elif method == "sa":
            tr0 = []
            b, c = mm_sa(ctx, BB, seed=seed, stop_at=I.lb0, trace=tr0, deadline=dl, **CFG["sa_mm"])
            assert c <= BB
            ms = b[3] if feas(b) else None
            if ms is not None:
                assert ctx.feasible(b[1], b[2])
            tr = _tr2(tr0)
        elif method == "gnn":
            tr0 = []
            b, c = mm_gnn(ctx, net("mm"), BB, seed=seed, stop_at=I.lb0, rate=rate, trace=tr0, deadline=dl)
            assert c <= BB
            ms = b[3] if feas(b) else None
            if ms is not None:
                assert ctx.feasible(b[1], b[2])
            tr = _tr2(tr0)
        elif method == "chuffed":
            hb, used = mm_human(ctx, 5)
            hub = int(hb[3]) if feas(hb) else int(I.T)
            tl = max(0.0, dl - time.time()) if T else max(0.0, B - used) / rate
            r = chuffed_mm(I, tl, seed, hub, total_wall=bool(T)) if tl > 0.001 else dict(ms=None, st=None, md=None, tr=[], status="NO_TIME")
            if r["st"] is not None:
                assert ctx.feasible(r["st"], r["md"])
                assert r["ms"] == int(max(r["st"] + I.durm[np.arange(I.n), r["md"]]))
            cand = [x for x in ((int(hb[3]) if feas(hb) else None), r["ms"]) if x is not None]
            ms = min(cand) if cand else None
            out[f"status_{B}"] = r["status"]
            mlb = ms if r["status"] == "OPTIMAL_SOLUTION" else None
            tr = ([[used, int(hb[3]), 0.0]] if feas(hb) else []) + [[used + round(t * rate), v, t] for t, v in r["tr"]]
        elif method == "cpsat":
            hint = ub = None; used = 0
            if CFG["cpsat_warm"]:
                hb, used = mm_human(ctx, 5)
                if feas(hb):
                    hint, ub = (hb[1], hb[2]), int(hb[3])
                ws = CFG.get("cpsat_ws", "rules")
                if isinstance(ws, dict):
                    ws = ws.get("time" if T else str(B), "rules")
                if str(ws).startswith("ga:"):
                    fr_, _, ck = str(ws)[3:].partition("@")
                    fr = float(fr_)
                    hc = dict(CFG["hartmann_mm"][ck or ("50000" if T else str(B))])
                    if T:
                        gb, gc = mm_ga_h(ctx, 10 ** 9, seed=seed, deadline=t0 + fr * T, **hc)
                    else:
                        gb, gc = mm_ga_h(ctx, max(1, int(fr * B) - used), seed=seed, **hc)
                    used += gc
                    if gb is not None and gb[4] == 0 and (ub is None or int(gb[3]) < ub):
                        assert ctx.feasible(gb[1], gb[2])
                        hint, ub = (gb[1], gb[2]), int(gb[3])
            tl = max(0.0, dl - time.time()) if T else max(0.0, B - used) / rate
            r = cpsat_mm(I, tl, seed, hint=hint, ub=ub)
            ms, mlb = r["ms"], r["lb"]
            if ms is None and hint is not None:
                ms = ub; out[f"status_{B}"] = "WARM_START_ONLY"
            else:
                out[f"status_{B}"] = r["status"]
            if r["st"] is not None:
                assert ctx.feasible(r["st"], r["md"])
                assert r["ms"] == int(max(r["st"] + I.durm[np.arange(I.n), r["md"]]))
            tr = ([[used, int(ub), 0.0, None]] if hint is not None else []) + \
                 [[used + round(t * rate), v, t, bb] for t, v, bb in r["tr"]]
        out[f"ms_{B}"] = ms; out[f"lb_{B}"] = mlb
        out[f"t_{B}"] = round(time.time() - t0, 3); out[f"trace_{B}"] = tr
    return out


if __name__ == "__main__":
    setname, method, seed, outp = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
    budgets = [x if x.startswith("t") else int(x) for x in (sys.argv[5] if len(sys.argv) > 5 else "1000,5000,50000").split(",")]
    files = files_of(setname)
    split = os.environ.get("PB_SPLIT")            # dev | test | (all)
    if split:
        names = sorted(nm for _, nm in files); dev = set(names[::20])
        files = [(f, nm) for f, nm in files if (nm in dev) == (split == "dev")]
    if os.environ.get("PB_ONLY"):
        keep = set(os.environ["PB_ONLY"].split(","))
        files = [(f, nm) for f, nm in files if nm in keep]
    lim = int(os.environ.get("PB_LIMIT", 0))
    if lim:
        files = files[:lim]
    done = set()
    if os.path.exists(outp):
        for l in open(outp):
            j = json.loads(l)
            if "error" not in j:
                done.add(j["name"])
    jobs = [(setname, f, nm, method, seed, budgets) for f, nm in files if nm not in done]
    print(f"{setname} {method} seed{seed}: {len(files)} instances, {len(jobs)} to run", flush=True)
    t0 = time.time(); k = 0
    with Pool(int(os.environ.get("NPROC", 15)), maxtasksperchild=50) as p, open(outp, "a") as fh:
        for r in p.imap_unordered(job, jobs, chunksize=1):
            fh.write(json.dumps(r) + "\n"); fh.flush(); k += 1
            if "error" in r:
                print("ERROR", r["name"], r["error"], r.get("tb", "")[-300:], flush=True)
            if k % 20 == 0 or k == len(jobs):
                print(f"{k}/{len(jobs)} done, {time.time() - t0:.0f}s", flush=True)
