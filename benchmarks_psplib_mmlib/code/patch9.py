"""Patch 9 (idempotent): method 'chuffed' (MiniZinc 2.9.4 + Chuffed 0.13.2, LCG; free search = VSIDS with restarts)
for single-mode RCPSP. Horizon = best priority-rule schedule (its schedules counted, like CP-SAT's warm start).
Schedule protocol: solver time limit = remaining budget / SGS rate (MiniZinc flattening not charged).
Time protocol: total wall-clock limit incl. flattening. Single thread."""
s = open("run_bench.py").read()
if "def chuffed_sm(" in s:
    print("already"); raise SystemExit
helper = '''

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
'''
s = s.replace("\n\n# ---- fine-grained PATH convergence", helper + "\n\n# ---- fine-grained PATH convergence", 1)
old = '''        elif method == "cpsat":
            hint = ub = None; used = 0
            if CFG["cpsat_warm"]:
                hms, _, hst, used = human_sm(inst)'''
new = '''        elif method == "chuffed":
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
                hms, _, hst, used = human_sm(inst)'''
assert s.count(old) == 1
s = s.replace(old, new)
open("run_bench.py", "w").write(s); print("run_bench: chuffed method")
