"""Development-split calibration of the baselines (never uses test instances).

usage: python tune_base.py <method> <variant-json> <out.jsonl> <budgets> <sets> [split]
method: gah (Hartmann GA, faithful) | sa (Bouleimen-Lecocq SA)
Scores each run against a reference: CP-SAT optimum (PSPLIB-MM) or the official
MMLIB upper bound (v2.1).
"""
import os
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import sys, json, csv
from multiprocessing import Pool
REFDIR = os.environ.get("REFDIR", "/home/claude/rcpsp/mmres")


def refs():
    R = {}
    for s in ["j10mm", "j12mm", "j14mm", "j16mm", "j18mm", "j20mm", "j30mm"]:
        p = f"{REFDIR}/ref_{s}.jsonl"
        if os.path.exists(p):
            for l in open(p):
                r = json.loads(l)
                if r.get("status") == "OPTIMAL":
                    R[(s, r["name"])] = r["cp_ms"]
    for row in csv.DictReader(open(f"{REFDIR}/mmlib_bks.csv")):
        R[(row["set"], row["file"].replace(".mm", ""))] = int(row["ub"])
    return R


def job(a):
    method, var, s, f, nm, seed, budgets = a
    from bench_data import parse_mm, reduce_modes
    from mm_core import MMCtx, mm_sa
    from hartmann_mm import mm_ga_h
    I, _ = reduce_modes(parse_mm(f, nm))
    out = dict(set=s, name=nm, seed=seed, var=var)
    if I is None:
        return out
    try:
        ctx = MMCtx(I)
    except AssertionError:
        return out
    v = json.loads(var)
    for B in budgets:
        if method == "gah":
            b, c = mm_ga_h(ctx, B, seed=seed, **v)
            assert c <= B
            out[str(B)] = b[3] if b[4] == 0 else None
            if b[4] == 0:
                assert ctx.feasible(b[1], b[2])
        else:
            b, c = mm_sa(ctx, B, seed=seed, stop_at=I.lb0, **v)
            assert c <= B
            out[str(B)] = b[3] if b[0] <= ctx.Tub else None
    return out


if __name__ == "__main__":
    from mm_bench import split_files
    method, var, outp, budgets, sets = sys.argv[1:6]
    split = sys.argv[6] if len(sys.argv) > 6 else "dev"
    seeds = int(os.environ.get("NSEED", 1))
    budgets = [int(x) for x in budgets.split(",")]
    jobs = [(method, var, s, f, nm, sd, budgets) for s in sets.split(",") for f, nm in split_files(s, split)
            for sd in range(seeds)]
    with Pool(int(os.environ.get("NPROC", 2))) as p, open(outp, "a") as fh:
        for r in p.imap_unordered(job, jobs, chunksize=2):
            fh.write(json.dumps(r) + "\n"); fh.flush()
