"""Resumable, deadline-bounded job runner (for a host whose shells live < 45 s).
usage: python chunk_run.py <method> <variants.json> <sets> <budgets> <outdir> <deadline_s> [split]
Each variant k writes <outdir>/<method>_v<k>.jsonl; finished (name, seed) pairs are skipped."""
import os
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import sys, json, time
from multiprocessing import Pool
from tune_base import job

if __name__ == "__main__":
    t0 = time.time()
    method, varfile, sets, budgets, outdir, deadline = sys.argv[1:7]
    split = sys.argv[7] if len(sys.argv) > 7 else "dev"
    deadline = float(deadline)
    budgets = [int(x) for x in budgets.split(",")]
    variants = json.load(open(varfile))
    from mm_bench import split_files
    os.makedirs(outdir, exist_ok=True)
    jobs = []
    for k, var in enumerate(variants, 1):
        p = f"{outdir}/{method}_v{k}.jsonl"
        done = set()
        if os.path.exists(p):
            done = {(json.loads(l)["name"], json.loads(l)["seed"]) for l in open(p)}
        for s in sets.split(","):
            for f, nm in split_files(s, split):
                if (nm, 0) not in done:
                    jobs.append((k, (method, json.dumps(var), s, f, nm, 0, budgets)))
    print("pending", len(jobs), flush=True)
    if not jobs:
        sys.exit(0)
    fh = {k: open(f"{outdir}/{method}_v{k}.jsonl", "a") for k in range(1, len(variants) + 1)}
    ks = [k for k, _ in jobs]
    pool = Pool(int(os.environ.get("NPROC", 4)))
    it = pool.imap(job, [a for _, a in jobs], chunksize=1)
    n = 0
    for i, r in enumerate(it):
        fh[ks[i]].write(json.dumps(r) + "\n"); fh[ks[i]].flush(); n += 1
        if time.time() - t0 > deadline:
            break
    pool.terminate()
    print("wrote", n, flush=True)
