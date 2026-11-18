"""Patch 11 (idempotent): multi-mode CP-SAT warm start from Hartmann's MM-GA (same per-budget scheme as single
mode: cpsat_ws dict, 'ga:<frac>[@cfgkey]', Hartmann MM configuration of that budget) and method 'chuffed' for
multi-mode (MiniZinc mrcpsp.mzn, Chuffed free search, horizon = best priority-rule schedule, counted)."""
s = open("run_bench.py").read()
if "def chuffed_mm(" in s:
    print("already"); raise SystemExit
helper = '''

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
'''
s = s.replace("\n\n# ---- fine-grained PATH convergence", helper + "\n\n# ---- fine-grained PATH convergence", 1)

old = '''        elif method == "cpsat":
            hint = ub = None; used = 0
            if CFG["cpsat_warm"]:
                hb, used = mm_human(ctx, 5)
                if feas(hb):
                    hint, ub = (hb[1], hb[2]), int(hb[3])'''
new = '''        elif method == "chuffed":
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
                        hint, ub = (gb[1], gb[2]), int(gb[3])'''
assert s.count(old) == 1
s = s.replace(old, new)
open("run_bench.py", "w").write(s); print("run_bench: MM chuffed + MM CP-SAT GA warm start")
