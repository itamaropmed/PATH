"""Reference optima for PSPLIB J30 (the PSPLIB solution files are offline): CP-SAT until proven optimal.
Output ref/j30_opt.csv: name,opt,lb,status,seconds   (status OPTIMAL = proven)."""
import os, sys, csv, time
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(__file__))
from run_bench import files_of, parse_sm, cpsat_sm


def one(a):
    f, nm = a
    from ortools.sat.python import cp_model
    inst = parse_sm(f, nm)
    r = cpsat_sm(inst, float(os.environ.get("TL", 120)), 0)
    return nm, r["ms"], r["lb"], r["status"], round(r["t"], 2)


if __name__ == "__main__":
    out = os.path.expanduser("~/PATH_Benchmarks/ref/j30_opt.csv")
    fs = files_of("j30")
    with Pool(int(os.environ.get("NPROC", 6))) as p:
        rows = sorted(p.imap_unordered(one, fs))
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["name", "opt", "lb", "status", "seconds"]); w.writerows(rows)
    print(sum(r[3] == "OPTIMAL" for r in rows), "of", len(rows), "proven optimal")
