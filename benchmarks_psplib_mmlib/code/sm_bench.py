"""Single-mode benchmark on Patterson, RG30 and RG300 (strict schedule budgets).

Methods exactly as in the J30/J60/J120 study: PATH v4 (frozen, no retuning),
Hartmann SAGA (2002), SAGA+FBI, Bouleimen & Lecocq SA, GNN policy (PPO, J90),
plus a Human scheduler (best of LFT/LST/MSLK/MTS/GRPW, one serial-SGS pass each).
Usage: python sm_bench.py <set> <out.jsonl> <nseed> <budgets> [stride]
"""
import os
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import sys, json, time
import numpy as np
from multiprocessing import Pool
_net = None


def net():
    global _net
    if _net is None:
        from baselines import GNNNumpy
        _net = GNNNumpy("gnn_policy.npz")
    return _net


def human_sm(inst):
    import heapq
    from core import serial_sgs, makespan
    n = inst.n
    reach = [set() for _ in range(n)]
    from core import topo_order
    for a in reversed(topo_order(n, inst.pred)):
        for b in inst.succ[a]:
            reach[a] |= reach[b] | {b}
    rules = {"LFT": inst.lf, "LST": inst.ls, "MSLK": inst.ls - inst.es,
             "MTS": -np.array([len(r) for r in reach]),
             "GRPW": -np.array([inst.dur[a] + sum(inst.dur[b] for b in inst.succ[a]) for a in range(n)])}
    best = None
    for nm, pr in rules.items():
        indeg = [len(p) for p in inst.pred]
        h = [(float(pr[a]), a) for a in range(n) if indeg[a] == 0]
        heapq.heapify(h); out = []
        while h:
            _, a = heapq.heappop(h); out.append(a)
            for b in inst.succ[a]:
                indeg[b] -= 1
                if indeg[b] == 0:
                    heapq.heappush(h, (float(pr[b]), b))
        st = serial_sgs(np.array(out, np.int32), inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
        ms = int(makespan(st, inst.dur))
        if best is None or ms < best[0]:
            best = (ms, nm)
    return best


def pad_inst(inst, R=4):
    """GNN features need 4 resource columns (trained width); pad with empty resources."""
    from bench_data import SMInst
    if inst.R >= R:
        return inst
    req = np.concatenate([inst.req, np.zeros((inst.n, R - inst.R), np.int32)], 1)
    cap = np.concatenate([inst.cap, np.ones(R - inst.R, np.int32)])
    return SMInst(inst.name, inst.dur, req, cap, inst.succ)


def job(a):
    try:
        return _job(a)
    except Exception as e:
        import traceback
        return dict(name=a[1], seed=a[2], error=repr(e), tb=traceback.format_exc()[-800:])


def _job(a):
    f, nm, seed, budgets, methods = a
    from bench_data import parse_rcp
    from path_v3 import run, energy_lb, measure_rate
    from saga import saga
    from baselines import sa_bl, gnn_run_np
    from core import check_feasible
    inst = parse_rcp(f, nm)
    lb = max(inst.lb0, energy_lb(inst))
    out = dict(name=nm, seed=seed, lb0=inst.lb0, lbE=lb)
    rate = measure_rate(inst)
    out["rate"] = round(rate)
    gi = pad_inst(inst)
    for B in budgets:
        t = time.time()
        if "path" in methods:
            r = run(inst, B=B, seed=seed); assert r["units"] <= B
            out[f"path_{B}"] = r["ms"]; out[f"path_{B}_masters"] = r["masters"]; out[f"path_lb_{B}"] = r["lb"]
        if "saga" in methods:
            st, ms, c, _ = saga(inst, B, seed=seed, pop=40 if B < 50000 else 100, stop_at=lb)
            assert c <= B and check_feasible(inst, st); out[f"saga_{B}"] = int(ms)
        if "sagafbi" in methods:
            st, ms, c, _ = saga(inst, B, seed=seed, pop=40, use_fbi=True, stop_at=lb)
            assert c <= B and check_feasible(inst, st); out[f"sagafbi_{B}"] = int(ms)
        if "sa" in methods:
            st, ms, c = sa_bl(inst, B, seed, lb); assert c <= B and check_feasible(inst, st)
            out[f"sa_{B}"] = ms
        if "gnn" in methods:
            st, ms, c = gnn_run_np(net(), gi, B, seed, lb, rate); assert c <= B
            assert check_feasible(inst, st)
            out[f"gnn_{B}"] = ms
        out[f"t_{B}"] = round(time.time() - t, 2)
    if "human" in methods and seed == 0:
        out["human"], out["human_rule"] = human_sm(inst)
    return out


if __name__ == "__main__":
    from bench_data import sm_files
    setname, outp, nseed = sys.argv[1], sys.argv[2], int(sys.argv[3])
    budgets = tuple(int(x) for x in sys.argv[4].split(","))
    stride = int(sys.argv[5]) if len(sys.argv) > 5 else 1
    methods = (sys.argv[6] if len(sys.argv) > 6 else "path,saga,sagafbi,sa,gnn,human").split(",")
    files = sm_files(setname)[::stride]
    done = set()
    if os.path.exists(outp):
        done = {(json.loads(l)["name"], json.loads(l)["seed"]) for l in open(outp)}
    jobs = [(f, nm, s, budgets, methods) for s in range(nseed) for f, nm in files if (nm, s) not in done]
    with Pool(int(os.environ.get("NPROC", 2))) as p, open(outp, "a") as fh:
        for r in p.imap_unordered(job, jobs, chunksize=2):
            fh.write(json.dumps(r) + "\n"); fh.flush()
