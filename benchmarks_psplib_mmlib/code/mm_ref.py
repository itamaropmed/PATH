"""Reference values for the multi-mode sets: CPM lower bound (shortest modes),
energy bound, and a CP-SAT run (optimal makespan where proven, else best
found + bound). Usage: python mm_ref.py <set> <out.jsonl> <timelimit>"""
import os, sys, json
from multiprocessing import Pool


def job(a):
    f, nm, tl = a
    from bench_data import parse_mm, reduce_modes
    from mm_core import cp_solve_mm
    I, _ = reduce_modes(parse_mm(f, nm))
    if I is None:
        return dict(name=nm, infeasible=True)
    r = cp_solve_mm(I, tl=tl, workers=1)
    return dict(name=nm, lb0=I.lb0, status=r["status"], cp_ms=r["ms"], cp_lb=r["lb"],
                infeasible=r["status"] == "INFEASIBLE")


if __name__ == "__main__":
    from bench_data import mm_files
    s, outp, tl = sys.argv[1], sys.argv[2], float(sys.argv[3])
    done = {json.loads(l)["name"] for l in open(outp)} if os.path.exists(outp) else set()
    jobs = [(f, nm, tl) for f, nm in mm_files(s) if nm not in done]
    with Pool(int(os.environ.get("NPROC", 1))) as p, open(outp, "a") as fh:
        for r in p.imap_unordered(job, jobs, chunksize=4):
            fh.write(json.dumps(r) + "\n"); fh.flush()
