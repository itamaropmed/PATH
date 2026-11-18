"""Resumable equal-time runner. usage: python chunk_eq.py <set> <out.jsonl> <methods> <budget_s> <deadline_s>
env: PART=k/m (instances with index % m == k), SEED (default 0), NPROC."""
import os
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import sys, json, time
from multiprocessing import Pool
from mm_bench2 import job


def _warm():
    """Compile/initialize both methods once per worker on a development instance (not reported)."""
    from mm_bench import split_files
    f, nm = split_files("mmlib50", "dev")[0]
    job((f, nm, 0, "time", [0.5], ["path", "cpsat"]))

if __name__ == "__main__":
    t0 = time.time()
    setname, outp, methods, budget, deadline = sys.argv[1:6]
    from mm_bench import split_files
    files = split_files(setname, "test")
    k, m = map(int, os.environ.get("PART", "0/1").split("/"))
    files = [x for i, x in enumerate(files) if i % m == k]
    seed = int(os.environ.get("SEED", "0"))
    done = set()
    if os.path.exists(outp):
        done = {json.loads(l)["name"] for l in open(outp)}
    jobs = [(f, nm, seed, "time", [float(budget)], methods.split(",")) for f, nm in files if nm not in done]
    print("pending", len(jobs), flush=True)
    if not jobs:
        sys.exit(0)
    pool = Pool(int(os.environ.get("NPROC", 2)), initializer=_warm)
    n = 0
    with open(outp, "a") as fh:
        for r in pool.imap_unordered(job, jobs, chunksize=1):
            fh.write(json.dumps(r) + "\n"); fh.flush(); n += 1
            if time.time() - t0 > float(deadline):
                break
    pool.terminate()
    print("wrote", n, flush=True)
