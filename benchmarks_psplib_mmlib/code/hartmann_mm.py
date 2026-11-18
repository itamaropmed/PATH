"""Faithful reimplementation of Hartmann's multi-mode GA.

Source: S. Hartmann, "Project scheduling with multiple modes: a genetic algorithm",
Manuskript 435, Univ. Kiel (1997); journal version Annals of OR 102 (2001).
Best configuration of the paper (Sec. 5.2):
  * genotype: precedence-feasible activity list + mode list (indexed by activity);
  * two-point crossover on the activity list (cuts p1 <= p2 drawn at random);
    the mode list takes the genes of activities 1..p2 from the mother and the
    rest from the father ("general" variant);
  * mutation applied to every child: adjacent swaps on the list (if precedence
    allows) and random mode changes, each with probability p_mut per gene;
  * deterministic survival of the POP fittest of parents and children;
  * ISL = 2 islands with POP = 50, no migration;
  * fitness = makespan if nonrenewable-feasible, otherwise T + excess, with T
    the sum of maximal durations;
  * local search: single-pass multi-mode left shift on nonrenewable-feasible
    schedules (modes tried in non-decreasing duration, first feasible left shift
    taken), without inheritance (the paper's best variant).
Every individual (decode + local search) counts as one schedule.
"""
import numpy as np
from numba import njit
from core import _fits, seed_numba, biased_list, mutate_swap
from mm_core import MMCtx, mm_sgs, n_excess, ms_of


@njit(cache=True)
def crossover2_cuts(mo, fa):
    n = mo.shape[0]
    q1 = np.random.randint(0, n + 1)
    q2 = np.random.randint(0, n + 1)
    if q1 > q2:
        q1, q2 = q2, q1
    child = np.empty(n, np.int32)
    used = np.zeros(n, np.bool_)
    k = 0
    for i in range(q1):
        child[k] = mo[i]; used[mo[i]] = True; k += 1
    for i in range(n):
        if k >= q2:
            break
        if not used[fa[i]]:
            child[k] = fa[i]; used[fa[i]] = True; k += 1
    for i in range(n):
        if not used[mo[i]]:
            child[k] = mo[i]; used[mo[i]] = True; k += 1
    return child, q2


@njit(cache=True)
def mm_leftshift(order, start_in, modes_in, durm, rreq, nreq, rcap, ncap, pptr, pidx, nm, T):
    """Single-pass multi-mode left shift (Hartmann 1997, Sec. 4): for every activity
    in list order, try its modes in non-decreasing duration and take the first mode
    whose earliest precedence- and resource-feasible start finishes strictly earlier
    than now, without making the nonrenewable resources infeasible."""
    n = order.shape[0]
    R = rcap.shape[0]
    K = ncap.shape[0]
    start = start_in.copy()
    modes = modes_in.copy()
    usage = np.zeros((T, R), np.int32)
    for a in range(n):
        m = modes[a]
        for t in range(start[a], start[a] + durm[a, m]):
            for r in range(R):
                usage[t, r] += rreq[a, m, r]
    tot = np.zeros(K, np.int64)
    for a in range(n):
        for k in range(K):
            tot[k] += nreq[a, modes[a], k]
    req1 = np.zeros((1, R), np.int32)
    for idx in range(n):
        a = order[idx]
        m0 = modes[a]
        f0 = start[a] + durm[a, m0]
        est = 0
        for q in range(pptr[a], pptr[a + 1]):
            p = pidx[q]
            f = start[p] + durm[p, modes[p]]
            if f > est:
                est = f
        # remove a
        for t in range(start[a], f0):
            for r in range(R):
                usage[t, r] -= rreq[a, m0, r]
        # modes by non-decreasing duration
        ms_ = np.argsort(durm[a, :nm[a]], kind="mergesort")
        done = False
        for j in range(ms_.shape[0]):
            m = ms_[j]
            d = durm[a, m]
            if est + d >= f0:
                continue
            ok = True
            for k in range(K):
                if tot[k] - nreq[a, m0, k] + nreq[a, m, k] > ncap[k]:
                    ok = False
            if not ok:
                continue
            for r in range(R):
                req1[0, r] = rreq[a, m, r]
            t = est
            while t + d < f0:
                bad = _fits(usage, req1, rcap, 0, t, d, R)
                if bad < 0:
                    break
                t = bad + 1
            if t + d < f0:
                for k in range(K):
                    tot[k] += nreq[a, m, k] - nreq[a, m0, k]
                start[a] = t
                modes[a] = m
                done = True
                break
        m = modes[a]
        for t in range(start[a], start[a] + durm[a, m]):
            for r in range(R):
                usage[t, r] += rreq[a, m, r]
    return start, modes


def _list_from(st, d):
    return np.argsort(st.astype(np.int64) * 4096 + d, kind="mergesort").astype(np.int32)


def mm_ga_h(ctx: MMCtx, budget, seed=0, pop=50, islands=2, p_mut=0.05, ls="leftshift",
            inherit=False, init_repair=True, dedup=False, stop_at=None, deadline=None, trace=None, restart=None):
    """ls: 'leftshift' (Hartmann 1997 single-pass multi-mode left shift),
    'decoder' (mode improvement inside the SGS), or 'none'."""
    I = ctx.I
    rng = np.random.default_rng(seed)
    seed_numba(int(seed) + 1)
    excl = np.zeros(I.n, np.bool_)
    prio = I.lf.astype(np.float64)
    nr = np.maximum(ctx.nreq, 0)
    cnt = 0
    best = None

    def evaluate(lst, md):
        nonlocal cnt, best
        st, md2 = mm_sgs(lst, md, I.durm, I.rreq, ctx.nreq, I.rcap, ctx.ncap, I.pptr, I.pidx, I.T,
                         ls == "decoder")
        ex = int(n_excess(md2, nr, ctx.ncap))
        if ls == "leftshift" and ex == 0:
            st, md2 = mm_leftshift(lst, st, md2, I.durm, I.rreq, nr, I.rcap, ctx.ncap, I.pptr, I.pidx,
                                   I.nm.astype(np.int64), I.T)
        cnt += 1
        ms = int(ms_of(st, md2, I.durm))
        f = ctx.fitness(ms, ex)
        if best is None or f < best[0]:
            best = (f, st.copy(), md2.copy(), ms, ex)
        if trace is not None and ex == 0 and (not trace or ms < trace[-1][1]):
            trace.append((cnt, ms, __import__('time').time()))
        if inherit:
            d = I.durm[np.arange(I.n), md2]
            return (f, _list_from(st, d), md2.copy())
        return (f, lst, md if ls != "decoder" else md2)

    import time as _time
    t_start = _time.time()
    if restart:                          # Hartmann (1997/2001): islands of `restart` individuals each
        islands = max(1, -(-int(budget) // int(restart)))
        share = [min(int(restart), int(budget) - i * int(restart)) for i in range(islands)]
    else:
        share = [budget // islands + (1 if i < budget % islands else 0) for i in range(islands)]
    for isl in range(islands):
        lim = cnt + share[isl]
        dl = None if deadline is None else (deadline if restart else t_start + (deadline - t_start) * (isl + 1) / islands)
        if restart and deadline is not None and _time.time() >= deadline:
            break
        up = (lambda: False) if dl is None else (lambda: _time.time() > dl)
        P = []
        for i in range(pop):
            if cnt >= lim:
                break
            lst = biased_list(prio, I.pptr, I.pidx, I.sptr, I.sidx, 1.0, excl)
            md = ctx.random_modes(rng)
            if init_repair:
                md = ctx.repair_modes(md, rng)
            P.append(evaluate(lst, md))
        P.sort(key=lambda x: x[0])
        while cnt < lim and not up():
            if stop_at is not None and best[0] <= stop_at:
                break
            idx = rng.permutation(len(P))
            kids = []
            for i in range(0, len(idx) - 1, 2):
                m_, f_ = P[idx[i]], P[idx[i + 1]]
                for mo, fa in ((m_, f_), (f_, m_)):
                    if cnt >= lim or up():
                        break
                    c, q2 = crossover2_cuts(mo[1], fa[1])
                    c = mutate_swap(c, I.adj, p_mut)
                    md = np.where(np.arange(I.n) < q2, mo[2], fa[2]).astype(np.int32)
                    for a in range(I.n):
                        if I.nm[a] > 1 and rng.random() < p_mut:
                            md[a] = rng.integers(I.nm[a])
                    kids.append(evaluate(c, md))
            allp = P + kids
            allp.sort(key=lambda x: x[0])
            if dedup:
                seen, Q = set(), []
                for x in allp:
                    key = (x[1].tobytes(), x[2].tobytes())
                    if key not in seen:
                        seen.add(key); Q.append(x)
                allp = Q
            P = allp[:pop]
        if stop_at is not None and best[0] <= stop_at:
            break
    return best, cnt
