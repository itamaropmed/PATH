"""Deadline-bounded, resumable runner for mm_bench2 jobs (short-lived shells).
usage: python chunk_bench.py <set> <out.jsonl> <nseed> <proto> <budgets> <methods> <deadline_s>"""
import os
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import sys, json, time
from multiprocessing import Pool
from mm_bench2 import job

if __name__ == "__main__":
    t0 = time.time()
    setname, outp, nseed, proto, budgets, methods, deadline = sys.argv[1:8]
    from mm_bench import split_files
    budgets = [float(x) if proto == "time" else int(x) for x in budgets.split(",")]
    methods = methods.split(",")
    done = set()
    if os.path.exists(outp):
        done = {(json.loads(l)["name"], json.loads(l)["seed"]) for l in open(outp)}
    files = split_files(setname, "test")[::int(os.environ.get("STRIDE", "1"))]
    if os.environ.get("REV"):
        files = files[::-1]
    seeds = [int(x) for x in os.environ["SEEDS"].split(",")] if os.environ.get("SEEDS") else list(range(int(nseed)))
    jobs = [(f, nm, s, proto, budgets, methods) for s in seeds for f, nm in files if (nm, s) not in done]
    print("pending", len(jobs), flush=True)
    if not jobs:
        sys.exit(0)
    pool = Pool(int(os.environ.get("NPROC", 4)))
    n = 0
    with open(outp, "a") as fh:
        for r in pool.imap_unordered(job, jobs, chunksize=1):
            fh.write(json.dumps(r) + "\n"); fh.flush(); n += 1
            if time.time() - t0 > float(deadline):
                break
    pool.terminate()
    print("wrote", n, flush=True)
