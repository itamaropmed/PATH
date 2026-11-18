"""Hartmann (2002) self-adapting GA: activity list + SGS gene (serial/parallel),
two-point crossover, swap mutation, ranking (elitist) selection, schedule-count
stopping criterion. Optional FBI on offspring (off for the canonical SAGA)."""
from __future__ import annotations
import numpy as np
from core import (serial_sgs, parallel_sgs, makespan, biased_list, crossover2,
                  mutate_swap, seed_numba, fbi, list_from_schedule)


class Archive:
    """Keeps the best distinct schedules seen (for the PATH bank)."""
    def __init__(self, cap=400):
        self.cap = cap
        self.d = {}

    def add(self, ms, start):
        k = start.tobytes()
        if k not in self.d:
            self.d[k] = (ms, start.copy())
            if len(self.d) > 2 * self.cap:
                self.trim()

    def trim(self):
        items = sorted(self.d.items(), key=lambda kv: kv[1][0])[: self.cap]
        self.d = dict(items)

    def best(self, k=None):
        self.trim()
        v = sorted(self.d.values(), key=lambda x: x[0])
        return v if k is None else v[:k]


def decode(inst, lst, gene):
    if gene == 0:
        return serial_sgs(lst, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
    return parallel_sgs(lst, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)


def saga(inst, budget=50000, seed=0, pop=100, p_mut=0.05, p_gene=0.05,
         use_fbi=False, init_lists=None, archive=None, stop_at=None, deadline=None,
         init_pop=None, trace=None, init="lft", dedup=True):
    import time as _t
    rng = np.random.default_rng(seed)
    seed_numba(int(seed) + 1)
    prio = inst.lf.astype(np.float64)
    excl = np.zeros(inst.n, np.bool_)
    cnt = 0
    P = []

    def evaluate(lst, gene):
        nonlocal cnt
        st = decode(inst, lst, gene)
        cnt += 1
        it = min(6, (budget - cnt) // 2) if use_fbi else 0   # strict budget: FBI passes count
        if it > 0:
            st2, c = fbi(st, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx,
                         inst.sptr, inst.sidx, inst.T, it)
            cnt += c
            if makespan(st2, inst.dur) < makespan(st, inst.dur):
                st = st2
                lst = list_from_schedule(st, inst.dur)   # Lamarckian write-back
        ms = int(makespan(st, inst.dur))
        if trace is not None and (not trace or ms < trace[-1][1]):
            trace.append((cnt, ms, _t.time()))
        if archive is not None:
            archive.add(ms, st)
        return (ms, lst, gene, st)

    init_lists = init_lists or []
    if init_pop:                       # continue an already-evaluated population (no re-evaluation)
        P = list(init_pop)[:pop]
    for i in range(len(P), pop):
        if i > 0 and cnt >= budget:          # strict budget also for the initial population
            break
        if i < len(init_lists):
            lst = init_lists[i]
        else:
            pr_ = prio if (init == "lft" or rng.random() < 0.5) else inst.ls.astype(np.float64)
            lst = biased_list(pr_, inst.pptr, inst.pidx, inst.sptr, inst.sidx, 1.0, excl)
        P.append(evaluate(lst, int(rng.integers(2))))
    best = min(P, key=lambda x: x[0])
    saga.t_improve = _t.time()
    while cnt < budget:
        if stop_at is not None and best[0] <= stop_at:
            break
        if deadline is not None and _t.time() >= deadline:
            break
        idx = rng.permutation(len(P))
        kids = []
        for i in range(0, len(idx) - 1, 2):
            m, f = P[idx[i]], P[idx[i + 1]]
            for mo, fa in ((m, f), (f, m)):
                c = crossover2(mo[1], fa[1])
                c = mutate_swap(c, inst.adj, p_mut)
                g = mo[2] if rng.random() > p_gene else 1 - mo[2]
                kids.append(evaluate(c, g))
                if cnt >= budget:
                    break
            if cnt >= budget:
                break
        if not dedup:                    # Hartmann 2002: no anti-clone mechanism
            P = sorted(P + kids, key=lambda x: x[0])[:pop]
            if P[0][0] < best[0]:
                best = P[0]; saga.t_improve = _t.time()
            continue
        seen = set(); merged = []
        for ind in sorted(P + kids, key=lambda x: x[0]):
            h = ind[3].tobytes()
            if h in seen:
                continue
            seen.add(h); merged.append(ind)
        P = merged[:pop] if len(merged) >= pop // 2 else sorted(P + kids, key=lambda x: x[0])[:pop]
        if P[0][0] < best[0]:
            best = P[0]
            saga.t_improve = _t.time()
    return best[3], best[0], cnt, P
