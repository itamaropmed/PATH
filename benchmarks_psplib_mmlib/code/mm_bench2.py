"""MMLIB benchmark, second round (all caveats of round one addressed).

Methods
  path       PATH (frozen PATH-MM design, unchanged from round one)
  gah_paper  Hartmann GA, the paper's best configuration (2 islands x 50, single-pass
             multi-mode left shift without inheritance); reproduces Hartmann's own J10
             result (0.230% / 95.9% optimal vs 0.22% / 96.3% published, 3,000 schedules)
  gah_tuned  the same GA with population/islands chosen on the development split (1 x 40)
  sa         Bouleimen-Lecocq two-loop SA, parameters chosen on the development split
  gnn        PPO policy fine-tuned on multi-mode development instances
  human      best of five priority rules (single pass each, seed 0 only)
Protocols
  sched      Hartmann-Kolisch schedule budgets (every SGS pass = 1, CP-SAT time charged
             at the instance's pure-SGS rate)
  time       equal wall-clock seconds per method and instance (PATH may spend them on
             its CP-SAT masters); budgets argument = seconds
Split: every 20th instance (sorted by name) is development only; reported = test.
usage: python mm_bench2.py <set> <out.jsonl> <nseed> <sched|time> <budgets> [methods] [stride]
"""
import os
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import sys, json, time
from multiprocessing import Pool

GA_PAPER = dict(pop=50, islands=2)
GA_TUNED = dict(pop=40, islands=1)
SA_CFG = dict(improve=True, alpha=0.95, p0=0.2)
GNN_PATH = os.environ.get("GNN_NPZ", "/home/claude/rcpsp/gnn_policy_mm.npz")
_net = None


def net():
    global _net
    if _net is None:
        from baselines import GNNNumpy
        _net = GNNNumpy(GNN_PATH)
    return _net


def job(a):
    try:
        return _job(a)
    except Exception as e:
        import traceback
        return dict(name=a[1], seed=a[2], error=repr(e), tb=traceback.format_exc()[-800:])


def _job(a):
    f, nm, seed, proto, budgets, methods = a
    from bench_data import parse_mm, reduce_modes
    from mm_core import MMCtx, mm_sa, mm_human, mm_gnn, mm_rate
    from hartmann_mm import mm_ga_h
    import path_mm
    I, _ = reduce_modes(parse_mm(f, nm))
    out = dict(name=nm, seed=seed, proto=proto)
    if I is None:
        out["infeasible"] = True
        return out
    try:
        ctx = MMCtx(I)
    except AssertionError:
        out["infeasible"] = True
        return out
    out["lb0"] = I.lb0
    rate = mm_rate(ctx)
    out["rate"] = round(rate)
    for B in budgets:
        tag = f"{B}" if proto == "sched" else f"t{B}"
        for m in methods:
            if m == "human" and seed != 0:
                continue
            t = time.time()
            dl = None if proto == "sched" else time.time() + B
            big = B if proto == "sched" else 10 ** 9
            if m == "path":
                r = path_mm.run(I, B if proto == "sched" else 10 ** 9, seed=seed,
                                wall=None if proto == "sched" else B)
                if proto == "sched":
                    assert r["units"] <= B
                v = r["ms"]; out[f"path_{tag}_masters"] = r["masters"]; out[f"path_{tag}_lb"] = r["lb"]
            elif m in ("gah_paper", "gah_tuned"):
                b, c = mm_ga_h(ctx, big, seed=seed, deadline=dl, **(GA_PAPER if m == "gah_paper" else GA_TUNED))
                assert c <= big
                v = b[3] if b[4] == 0 else None
                if v is not None:
                    assert ctx.feasible(b[1], b[2])
            elif m == "sa":
                b, c = mm_sa(ctx, big, seed=seed, stop_at=I.lb0, deadline=dl, **SA_CFG)
                assert c <= big
                v = b[3] if b[0] <= ctx.Tub else None
                if v is not None:
                    assert ctx.feasible(b[1], b[2])
            elif m == "gnn":
                b, c = mm_gnn(ctx, net(), big, seed=seed, stop_at=I.lb0, rate=rate, deadline=dl)
                assert c <= big
                v = b[3] if b[0] <= ctx.Tub else None
                if v is not None:
                    assert ctx.feasible(b[1], b[2])
            elif m == "cpsat":
                assert proto == "time"
                from mm_core import cp_solve_mm
                import numpy as np
                r = cp_solve_mm(I, workers=1, seed=seed, deadline=dl)
                v = r["ms"]
                if v is not None:
                    assert ctx.feasible(r["st"], r["md"])
                    assert v == int(max(r["st"] + I.durm[np.arange(I.n), r["md"]]))
                out[f"cpsat_{tag}_status"] = r["status"]; out[f"cpsat_{tag}_lb"] = r["lb"]
            elif m == "human":
                if proto != "sched" or B != budgets[0]:
                    continue
                b, c = mm_human(ctx, B)
                v = b[3] if b[0] <= ctx.Tub else None
                out["human_rule"] = b[4]
                tag_h = "rule"
                out["human"] = v
                out["t_human"] = round(time.time() - t, 3)
                continue
            out[f"{m}_{tag}"] = v
            out[f"t_{m}_{tag}"] = round(time.time() - t, 3)
    return out


if __name__ == "__main__":
    from mm_bench import split_files
    setname, outp, nseed, proto, budgets = sys.argv[1:6]
    nseed = int(nseed)
    budgets = [float(x) if proto == "time" else int(x) for x in budgets.split(",")]
    methods = (sys.argv[6] if len(sys.argv) > 6 else "path,gah_paper,gah_tuned,sa,gnn,human").split(",")
    stride = int(sys.argv[7]) if len(sys.argv) > 7 else 1
    files = split_files(setname, "test")[::stride]
    done = set()
    if os.path.exists(outp):
        done = {(json.loads(l)["name"], json.loads(l)["seed"]) for l in open(outp)}
    jobs = [(f, nm, s, proto, budgets, methods) for s in range(nseed) for f, nm in files if (nm, s) not in done]
    with Pool(int(os.environ.get("NPROC", 2))) as p, open(outp, "a") as fh:
        for r in p.imap_unordered(job, jobs, chunksize=2):
            fh.write(json.dumps(r) + "\n"); fh.flush()
