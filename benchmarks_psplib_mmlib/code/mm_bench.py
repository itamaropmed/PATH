"""Multi-mode benchmark runner (strict Hartmann–Kolisch schedule budgets).

Methods: PATH (frozen v4 design, multi-mode), Hartmann (2001) MM-GA, MM-GA+FBI,
Bouleimen & Lecocq (2003) MM-SA, GNN policy (+lookahead mode rule), Human
(best of five priority rules, single pass each).
Split: every 20th instance of each set (sorted by name) is the development set
(used only to choose among PATH variants); all others are the test set.
Usage: python mm_bench.py <set> <out.jsonl> <nseed> <split: dev|test> [budgets] [variant]
"""
import os
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import sys, json, time
from multiprocessing import Pool

_net = None


def net():
    global _net
    if _net is None:
        from baselines import GNNNumpy
        _net = GNNNumpy("gnn_policy.npz")
    return _net


def split_files(setname, split):
    from bench_data import mm_files
    fs = mm_files(setname)
    return [x for i, x in enumerate(fs) if (i % 20 == 0) == (split == "dev")]


def job(a):
    try:
        return _job(a)
    except Exception as e:                 # never lose the chain; errors are reported and counted
        import traceback
        return dict(name=a[1], seed=a[2], error=repr(e), tb=traceback.format_exc()[-800:])


def _job(a):
    f, nm, seed, budgets, variant, methods = a
    from bench_data import parse_mm, reduce_modes
    from mm_core import MMCtx, mm_ga, mm_sa, mm_human, mm_gnn, mm_rate
    import path_mm
    I0 = parse_mm(f, nm)
    I, _ = reduce_modes(I0)
    out = dict(name=nm, seed=seed)
    if I is None:
        out["infeasible"] = True
        return out
    try:
        ctx = MMCtx(I)
    except AssertionError:                      # no nonrenewable-feasible mode assignment exists
        out["infeasible"] = True
        return out
    out["lb0"] = I.lb0
    rate = mm_rate(ctx)
    out["rate"] = round(rate)
    cfg = dict(path_mm.FROZEN_MM)
    if variant:
        cfg.update(json.loads(variant))
    for B in budgets:
        t = time.time()
        if "path" in methods:
            r = path_mm.run(I, B, seed=seed, cfg=cfg)
            assert r["units"] <= B
            out[f"path_{B}"] = r["ms"]; out[f"path_{B}_masters"] = r["masters"]
        if "ga" in methods:
            b, c, _ = mm_ga(ctx, B, seed=seed)
            assert c <= B
            out[f"ga_{B}"] = b[4] if b[5] == 0 else None
            assert b[5] > 0 or ctx.feasible(b[3], b[2])
        if "gafbi" in methods:
            b, c, _ = mm_ga(ctx, B, seed=seed, use_fbi=True)
            assert c <= B
            out[f"gafbi_{B}"] = b[4] if b[5] == 0 else None
        if "sa" in methods:
            b, c = mm_sa(ctx, B, seed=seed, stop_at=I.lb0)
            assert c <= B
            out[f"sa_{B}"] = b[3] if b[0] <= ctx.Tub else None
            assert b[0] > ctx.Tub or ctx.feasible(b[1], b[2])
        if "gnn" in methods:
            b, c = mm_gnn(ctx, net(), B, seed=seed, stop_at=I.lb0, rate=rate)
            assert c <= B
            out[f"gnn_{B}"] = b[3] if b[0] <= ctx.Tub else None
        if "human" in methods and seed == 0:
            b, c = mm_human(ctx, B)
            out[f"human_{B}"] = b[3] if b[0] <= ctx.Tub else None
            out["human_rule"] = b[4]
        out[f"t_{B}"] = round(time.time() - t, 2)
    return out


if __name__ == "__main__":
    setname, outp, nseed, split = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
    budgets = tuple(int(x) for x in (sys.argv[5] if len(sys.argv) > 5 else "1000,5000").split(","))
    variant = sys.argv[6] if len(sys.argv) > 6 else ""
    methods = (sys.argv[7] if len(sys.argv) > 7 else "path,ga,gafbi,sa,gnn,human").split(",")
    files = split_files(setname, split)
    done = set()
    if os.path.exists(outp):
        done = {(json.loads(l)["name"], json.loads(l)["seed"]) for l in open(outp)}
    jobs = [(f, nm, s, budgets, variant, methods) for s in range(nseed) for f, nm in files if (nm, s) not in done]
    with Pool(int(os.environ.get("NPROC", 2))) as p, open(outp, "a") as fh:
        for r in p.imap_unordered(job, jobs, chunksize=4):
            fh.write(json.dumps(r) + "\n"); fh.flush()
