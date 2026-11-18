"""Multi-mode RCPSP (MRCPSP) kernels and methods.

Decoders (numba):
  mm_sgs        serial SGS for a given (activity list, mode list); optional
                Hartmann (2001) single-pass improvement: when an activity is
                scheduled, another mode is taken if it finishes earlier and does
                not increase the nonrenewable excess; the genotype inherits it.
  mm_sgs_look   serial SGS with feasible-lookahead mode choice (used by the
                Human and GNN schedulers): the earliest-finishing mode whose
                nonrenewable request, together with the minimum request of all
                unscheduled activities, stays within capacity.
Fitness (Hartmann 2001): makespan if nonrenewable-feasible, else T + excess,
where T is the sum of maximal durations (an upper bound on any makespan).
Every decoder call counts as one schedule.
"""
from __future__ import annotations
import math
import numpy as np
from numba import njit
from core import _fits, makespan, seed_numba, biased_list, crossover2, mutate_swap, fbi


@njit(cache=True)
def n_excess(modes, nreq, ncap):
    n = modes.shape[0]
    K = ncap.shape[0]
    ex = 0
    for k in range(K):
        s = 0
        for a in range(n):
            s += nreq[a, modes[a], k]
        if s > ncap[k]:
            ex += s - ncap[k]
    return ex


@njit(cache=True)
def _est(start, dur_sel, a, pptr, pidx):
    est = 0
    for q in range(pptr[a], pptr[a + 1]):
        p = pidx[q]
        f = start[p] + dur_sel[p]
        if f > est:
            est = f
    return est


@njit(cache=True)
def _place(usage, req, cap, a, t, d, R):
    while True:
        bad = _fits(usage, req, cap, a, t, d, R)
        if bad < 0:
            return t
        t = bad + 1


@njit(cache=True)
def mm_sgs(order, modes_in, durm, rreq, nreq, rcap, ncap, pptr, pidx, T, improve):
    n = order.shape[0]
    R = rcap.shape[0]
    K = ncap.shape[0]
    modes = modes_in.copy()
    usage = np.zeros((T, R), np.int32)
    start = np.zeros(n, np.int32)
    dsel = np.zeros(n, np.int32)
    tot = np.zeros(K, np.int64)
    for a in range(n):
        for k in range(K):
            tot[k] += nreq[a, modes[a], k]
    M = durm.shape[1]
    req1 = np.zeros((1, R), np.int32)
    for idx in range(n):
        a = order[idx]
        est = _est(start, dsel, a, pptr, pidx)
        m0 = modes[a]
        for r in range(R):
            req1[0, r] = rreq[a, m0, r]
        t0 = _place(usage, req1, rcap, 0, est, durm[a, m0], R)
        bm, bt, bf = m0, t0, t0 + durm[a, m0]
        if improve:
            ex0 = 0
            for k in range(K):
                if tot[k] > ncap[k]:
                    ex0 += tot[k] - ncap[k]
            for m in range(M):
                if m == m0 or durm[a, m] >= bf - est:
                    continue
                if nreq[a, m, 0] < 0:
                    continue
                ex = 0
                for k in range(K):
                    s = tot[k] - nreq[a, m0, k] + nreq[a, m, k]
                    if s > ncap[k]:
                        ex += s - ncap[k]
                if ex > ex0:
                    continue
                for r in range(R):
                    req1[0, r] = rreq[a, m, r]
                t = _place(usage, req1, rcap, 0, est, durm[a, m], R)
                if t + durm[a, m] < bf:
                    bm, bt, bf = m, t, t + durm[a, m]
            if bm != m0:
                for k in range(K):
                    tot[k] += nreq[a, bm, k] - nreq[a, m0, k]
                modes[a] = bm
        start[a] = bt
        dsel[a] = durm[a, bm]
        for tau in range(bt, bt + dsel[a]):
            for r in range(R):
                usage[tau, r] += rreq[a, bm, r]
    return start, modes


@njit(cache=True)
def mm_sgs_look(order, durm, rreq, nreq, rcap, ncap, pptr, pidx, T, nm, minN):
    """feasible-lookahead mode choice (earliest finish). minN holds the requests of a
    nonrenewable-feasible reference assignment, so a feasible mode always exists."""
    n = order.shape[0]
    R = rcap.shape[0]
    K = ncap.shape[0]
    usage = np.zeros((T, R), np.int32)
    start = np.zeros(n, np.int32)
    dsel = np.zeros(n, np.int32)
    modes = np.zeros(n, np.int32)
    used = np.zeros(K, np.int64)
    rest = np.zeros(K, np.int64)
    for a in range(n):
        for k in range(K):
            rest[k] += minN[a, k]
    req1 = np.zeros((1, R), np.int32)
    for idx in range(n):
        a = order[idx]
        for k in range(K):
            rest[k] -= minN[a, k]
        est = _est(start, dsel, a, pptr, pidx)
        bm, bt, bf = -1, 0, 1 << 30
        for m in range(nm[a]):
            ok = True
            for k in range(K):
                if used[k] + nreq[a, m, k] + rest[k] > ncap[k]:
                    ok = False
            if not ok:
                continue
            for r in range(R):
                req1[0, r] = rreq[a, m, r]
            t = _place(usage, req1, rcap, 0, est, durm[a, m], R)
            if t + durm[a, m] < bf:
                bm, bt, bf = m, t, t + durm[a, m]
        if bm < 0:                      # cannot happen after preprocessing; fall back to min-N mode
            best = 1 << 60
            for m in range(nm[a]):
                s = 0
                for k in range(K):
                    s += nreq[a, m, k]
                if s < best:
                    best, bm = s, m
            for r in range(R):
                req1[0, r] = rreq[a, bm, r]
            bt = _place(usage, req1, rcap, 0, est, durm[a, bm], R)
        modes[a] = bm
        for k in range(K):
            used[k] += nreq[a, bm, k]
        start[a] = bt
        dsel[a] = durm[a, bm]
        for tau in range(bt, bt + dsel[a]):
            for r in range(R):
                usage[tau, r] += rreq[a, bm, r]
    return start, modes


@njit(cache=True)
def ms_of(start, modes, durm):
    m = 0
    for a in range(start.shape[0]):
        f = start[a] + durm[a, modes[a]]
        if f > m:
            m = f
    return m


class MMCtx:
    """Per-instance arrays + helpers shared by all methods."""
    def __init__(self, I):
        self.I = I
        self.nreq = I.nreq if I.K > 0 else np.zeros((I.n, I.M, 1), np.int64)
        self.ncap = I.ncap if I.K > 0 else np.zeros(1, np.int64) + (1 << 40)
        self.minN = np.array([[min(I.nreq[a, m, k] for m in range(I.nm[a])) for k in range(self.ncap.shape[0])]
                              for a in range(I.n)], np.int64) if I.K > 0 else np.zeros((I.n, 1), np.int64)
        # padded modes must never be chosen: mark with negative nonrenewable request
        self.nreq = self.nreq.copy()
        for a in range(I.n):
            for m in range(I.nm[a], I.M):
                self.nreq[a, m, :] = -1
        self.Tub = int(I.durm.max(axis=1).sum())
        self.ref = self._ref_modes()

    def _ref_modes(self):
        """A nonrenewable-feasible mode assignment (preprocessing, identical for all
        methods): Hartmann's random repair, then a tiny CP-SAT feasibility model on the
        modes only if the repair fails. No schedule is generated."""
        I = self.I
        nr = np.maximum(self.nreq, 0)
        rng = np.random.default_rng(12345)
        base = np.array([int(np.argmin(nr[a, :I.nm[a]].sum(axis=1))) for a in range(I.n)], np.int32)
        if n_excess(base, nr, self.ncap) == 0:
            return base
        for _ in range(50):
            md = self.repair_modes(base.copy() if _ == 0 else self.random_modes(rng), rng, 20 * I.n)
            if n_excess(md, nr, self.ncap) == 0:
                return md
        from ortools.sat.python import cp_model
        m = cp_model.CpModel()
        X = [[m.NewBoolVar("") for _ in range(I.nm[a])] for a in range(I.n)]
        for a in range(I.n):
            m.AddExactlyOne(X[a])
        for k in range(I.K):
            m.Add(sum(int(nr[a, j, k]) * X[a][j] for a in range(I.n) for j in range(I.nm[a])) <= int(self.ncap[k]))
        sv = cp_model.CpSolver(); sv.parameters.max_time_in_seconds = 10; sv.parameters.num_workers = 1
        r = sv.Solve(m)
        assert r in (cp_model.OPTIMAL, cp_model.FEASIBLE), "no nonrenewable-feasible mode assignment"
        return np.array([next(j for j in range(I.nm[a]) if sv.Value(X[a][j])) for a in range(I.n)], np.int32)

    def decode(self, lst, modes, improve=True):
        I = self.I
        st, md = mm_sgs(lst, modes, I.durm, I.rreq, self.nreq, I.rcap, self.ncap,
                        I.pptr, I.pidx, I.T, improve)   # padded modes carry nreq = -1 (skipped)
        ex = n_excess(md, np.maximum(self.nreq, 0), self.ncap)
        ms = int(ms_of(st, md, I.durm))
        return st, md, ms, int(ex)

    def fitness(self, ms, ex):
        return ms if ex == 0 else self.Tub + ex

    def decode_look(self, lst):
        I = self.I
        nr = np.maximum(self.nreq, 0)
        refN = nr[np.arange(I.n), self.ref]
        st, md = mm_sgs_look(lst, I.durm, I.rreq, nr, I.rcap, self.ncap,
                             I.pptr, I.pidx, I.T, I.nm, refN)
        ex = n_excess(md, np.maximum(self.nreq, 0), self.ncap)
        return st, md, int(ms_of(st, md, I.durm)), int(ex)

    def sel(self, modes):
        I = self.I
        a = np.arange(I.n)
        return I.durm[a, modes].astype(np.int32), I.rreq[a, modes].astype(np.int32)

    def justify(self, st, modes, it):
        """FBI with fixed modes (counts SGS passes)."""
        I = self.I
        d, r = self.sel(modes)
        s2, c = fbi(st, d, r, I.rcap, I.pptr, I.pidx, I.sptr, I.sidx, I.T, it)
        return (s2 if makespan(s2, d) <= makespan(st, d) else st), int(c)

    def feasible(self, st, modes):
        I = self.I
        if n_excess(modes, np.maximum(self.nreq, 0), self.ncap) > 0:
            return False
        for a in range(I.n):
            if modes[a] >= I.nm[a]:
                return False
            for b in I.succ[a]:
                if st[b] < st[a] + I.durm[a, modes[a]]:
                    return False
        T = int(max(st + I.durm[np.arange(I.n), modes])) + 1
        use = np.zeros((T, I.R), np.int64)
        for a in range(I.n):
            m = modes[a]
            use[st[a]:st[a] + I.durm[a, m]] += I.rreq[a, m]
        return bool((use <= I.rcap).all())

    def random_modes(self, rng):
        return np.array([rng.integers(self.I.nm[a]) for a in range(self.I.n)], np.int32)

    def repair_modes(self, modes, rng, tries=None):
        """Hartmann (2001) initial-population improvement of nonrenewable feasibility:
        random single-mode changes are kept if they do not increase the excess
        (no schedule is generated, so nothing is counted)."""
        I = self.I
        nr = np.maximum(self.nreq, 0)
        ex = n_excess(modes, nr, self.ncap)
        tries = tries or 4 * I.n
        for _ in range(tries):
            if ex == 0:
                break
            a = int(rng.integers(I.n))
            if I.nm[a] < 2:
                continue
            m = int(rng.integers(I.nm[a]))
            old = modes[a]
            modes[a] = m
            e2 = n_excess(modes, nr, self.ncap)
            if e2 <= ex:
                ex = e2
            else:
                modes[a] = old
        return modes


# ─────────────────────── Hartmann (2001) multi-mode GA ───────────────────────
def mm_ga(ctx: MMCtx, budget, seed=0, pop=40, p_mut=0.05, improve=True, use_fbi=False,
          archive=None, stop_at=None, init_pop=None, lamarck=True, trace=None, leftshift=False):
    """Genotype (activity list, mode list). Two-point crossover on the list, the mode
    list is recombined with the same cut points (inherited from the parent that
    provides the position); mutation: adjacent swap (precedence-feasible) and
    random mode change with p_mut; ranking selection (keep the best `pop` of
    parents ∪ children, duplicates removed). Decoder: serial SGS with the
    single-pass mode improvement (inherited, Lamarckian)."""
    I = ctx.I
    rng = np.random.default_rng(seed)
    seed_numba(int(seed) + 1)
    excl = np.zeros(I.n, np.bool_)
    prio = I.lf.astype(np.float64)
    cnt = 0
    P = list(init_pop)[:pop] if init_pop else []

    def evaluate(lst, md):
        nonlocal cnt
        st, md2, ms, ex = ctx.decode(lst, md, improve)
        cnt += 1
        md_gen = md2
        if leftshift and ex == 0:
            from hartmann_mm import mm_leftshift
            st, md2 = mm_leftshift(lst, st, md2, I.durm, I.rreq, np.maximum(ctx.nreq, 0), I.rcap, ctx.ncap,
                                   I.pptr, I.pidx, I.nm.astype(np.int64), I.T)
            ms = int(ms_of(st, md2, I.durm))
        if use_fbi and ex == 0:
            it = min(4, (budget - cnt) // 2)
            if it > 0:
                st2, c = ctx.justify(st, md2, it)
                cnt += c
                d, _ = ctx.sel(md2)
                ms2 = int(makespan(st2, d))
                if ms2 < ms:
                    st, ms = st2, ms2
                    lst = np.argsort(st * 4096 + st + d, kind="mergesort").astype(np.int32)
        f = ctx.fitness(ms, ex)
        if archive is not None and ex == 0:
            archive.add(ms, st, md2)
        if trace is not None and ex == 0 and (not trace or ms < trace[-1][1]):
            trace.append((cnt, ms, __import__("time").time()))
        return (f, lst, (md_gen if leftshift else md2) if lamarck else md, st, ms, ex)

    for i in range(len(P), pop):
        if i > 0 and cnt >= budget:
            break
        lst = biased_list(prio, I.pptr, I.pidx, I.sptr, I.sidx, 1.0, excl)
        md = ctx.repair_modes(ctx.random_modes(rng), rng)
        P.append(evaluate(lst, md))
    P.sort(key=lambda x: x[0])
    while cnt < budget:
        if stop_at is not None and P[0][0] <= stop_at:
            break
        idx = rng.permutation(len(P))
        kids = []
        for i in range(0, len(idx) - 1, 2):
            m_, f_ = P[idx[i]], P[idx[i + 1]]
            for mo, fa in ((m_, f_), (f_, m_)):
                c = crossover2(mo[1], fa[1])
                c = mutate_swap(c, I.adj, p_mut)
                q = int(rng.integers(I.n + 1))
                md = np.where(np.arange(I.n) < q, mo[2], fa[2]).astype(np.int32)
                for a in range(I.n):
                    if I.nm[a] > 1 and rng.random() < p_mut:
                        md[a] = rng.integers(I.nm[a])
                kids.append(evaluate(c, md))
                if cnt >= budget:
                    break
            if cnt >= budget:
                break
        seen, merged = set(), []
        for ind in sorted(P + kids, key=lambda x: x[0]):
            h = ind[3].tobytes() + ind[2].tobytes()
            if h in seen:
                continue
            seen.add(h); merged.append(ind)
        P = merged[:pop] if len(merged) >= pop // 2 else sorted(P + kids, key=lambda x: x[0])[:pop]
    best = P[0]
    return best, cnt, P


# ─────────────────────── Bouleimen & Lecocq (2003) MM-SA ───────────────────────
def mm_sa(ctx: MMCtx, budget, seed=0, stop_at=0, alpha=0.9, co=0.5, ci=0.25, p0=0.5,
          improve=False, reheat=1e-3, deadline=None, trace=None):
    """Two embedded SA loops (Bouleimen & Lecocq 2003, multi-mode version):
    an outer loop over mode assignments (a move changes the mode of one activity,
    only nonrenewable-feasible assignments are visited) and, for every accepted
    mode assignment, an inner loop over activity lists (shift one activity within
    its precedence window). Serial SGS, plain decoding (no mode improvement),
    T0 calibrated from uphill moves, geometric cooling, reheating from the best."""
    from baselines import lft_list
    I = ctx.I
    rng = np.random.default_rng(seed + 7)
    seed_numba(seed + 7)
    nr = np.maximum(ctx.nreq, 0)
    # feasible start: lookahead decode of the LFT list
    lst = _lft_list_mm(I)
    st, md, ms, ex = ctx.decode_look(lst)
    cnt = 1
    cur_l, cur_m, cur_f = lst.copy(), md.copy(), ctx.fitness(ms, ex)
    best = (cur_f, st, md.copy(), ms)
    pos = np.empty(I.n, np.int64)

    def ev(l, m):
        nonlocal cnt
        s, m2, ms_, ex_ = ctx.decode(l, m, improve)
        cnt += 1
        if trace is not None and ex_ == 0 and (not trace or ms_ < trace[-1][1]):
            trace.append((cnt, int(ms_)))
        return ctx.fitness(ms_, ex_), s, m2, ms_

    # calibration
    ups = []
    for _ in range(min(30, max(1, budget // 20))):
        if cnt >= budget:
            break
        l2 = _shift_move(cur_l, I, rng, pos)
        if l2 is None:
            continue
        f2, s2, m2, ms2 = ev(l2, cur_m)
        if f2 > cur_f:
            ups.append(f2 - cur_f)
        if f2 < best[0]:
            best = (f2, s2, m2.copy(), ms2)
    T0 = (np.mean(ups) / math.log(1.0 / p0)) if ups else 1.0
    temp = T0
    stuck = 0
    import time as _time
    while cnt < budget and best[0] > stop_at:
        if deadline is not None and _time.time() > deadline:
            break
        for _ in range(max(1, int(co * I.n))):                # outer: mode moves
            if cnt >= budget or (deadline is not None and _time.time() > deadline):
                break
            cand = [a for a in range(I.n) if I.nm[a] > 1]
            if not cand:                                      # single-mode project: list moves only
                l2 = _shift_move(cur_l, I, rng, pos)
                if l2 is None:
                    stuck += 1
                    if stuck > 200 * I.n:
                        return best, cnt
                    continue
                f3, s3, m3, ms3 = ev(l2, cur_m)
                d3 = f3 - cur_f
                if d3 <= 0 or rng.random() < math.exp(-d3 / max(temp, 1e-9)):
                    cur_l, cur_f = l2, f3
                    if f3 < best[0]:
                        best = (f3, s3, m3.copy(), ms3)
                continue
            a = cand[int(rng.integers(len(cand)))]
            m_new = cur_m.copy()
            m_new[a] = (cur_m[a] + 1 + int(rng.integers(I.nm[a] - 1))) % I.nm[a]
            if n_excess(m_new, nr, ctx.ncap) > 0:
                stuck += 1
                if stuck > 50 * I.n:                         # no feasible mode move: list moves only
                    l2 = _shift_move(cur_l, I, rng, pos)
                    if l2 is not None:
                        f3, s3, m3, ms3 = ev(l2, cur_m)
                        d3 = f3 - cur_f
                        if d3 <= 0 or rng.random() < math.exp(-d3 / max(temp, 1e-9)):
                            cur_l, cur_f = l2, f3
                            if f3 < best[0]:
                                best = (f3, s3, m3.copy(), ms3)
                    elif stuck > 200 * I.n:
                        return best, cnt
                continue
            stuck = 0
            f2, s2, m2, ms2 = ev(cur_l, m_new)
            d = f2 - cur_f
            if d <= 0 or rng.random() < math.exp(-d / max(temp, 1e-9)):
                cur_m, cur_f = m_new, f2
                if f2 < best[0]:
                    best = (f2, s2, m2.copy(), ms2)
                for _ in range(max(1, int(ci * I.n))):         # inner: list moves
                    if cnt >= budget:
                        break
                    l2 = _shift_move(cur_l, I, rng, pos)
                    if l2 is None:
                        continue
                    f3, s3, m3, ms3 = ev(l2, cur_m)
                    d3 = f3 - cur_f
                    if d3 <= 0 or rng.random() < math.exp(-d3 / max(temp, 1e-9)):
                        cur_l, cur_f = l2, f3
                        if f3 < best[0]:
                            best = (f3, s3, m3.copy(), ms3)
        temp *= alpha
        if temp < reheat * T0:
            temp = T0
    return best, cnt


def _lft_list_mm(I):
    import heapq
    indeg = [len(p) for p in I.pred]
    h = [(int(I.lf[a]), a) for a in range(I.n) if indeg[a] == 0]
    heapq.heapify(h); out = []
    while h:
        _, a = heapq.heappop(h); out.append(a)
        for b in I.succ[a]:
            indeg[b] -= 1
            if indeg[b] == 0:
                heapq.heappush(h, (int(I.lf[b]), b))
    return np.array(out, np.int32)


def _shift_move(lst, I, rng, pos):
    n = I.n
    pos[lst] = np.arange(n)
    i = int(rng.integers(1, n - 1))
    a = lst[i]
    lo = max([pos[p] + 1 for p in I.pred[a]], default=0)
    hi = min([pos[s] - 1 for s in I.succ[a]], default=n - 1)
    if hi <= lo:
        return None
    j = int(rng.integers(lo, hi + 1))
    if j == i:
        return None
    l2 = list(lst)
    l2.insert(j, l2.pop(i))
    return np.array(l2, np.int32)


# ─────────────────────────── Human scheduler ───────────────────────────
def human_rules(I):
    """Classic priority rules a human planner uses (Kolisch & Drexl 1997 style)."""
    n = I.n
    from core import topo_order
    reach = [set() for _ in range(n)]
    for a in reversed(I.topo):
        for b in I.succ[a]:
            reach[a] |= reach[b] | {b}
    tsucc = np.array([len(r) for r in reach])
    grpw = np.array([I.dmin[a] + sum(I.dmin[b] for b in I.succ[a]) for a in range(n)])
    return {"LFT": I.lf.astype(float), "LST": I.ls.astype(float), "MSLK": (I.ls - I.es).astype(float),
            "MTS": -tsucc.astype(float), "GRPW": -grpw.astype(float)}


def _rule_list(I, prio):
    import heapq
    indeg = [len(p) for p in I.pred]
    h = [(prio[a], a) for a in range(I.n) if indeg[a] == 0]
    heapq.heapify(h); out = []
    while h:
        _, a = heapq.heappop(h); out.append(a)
        for b in I.succ[a]:
            indeg[b] -= 1
            if indeg[b] == 0:
                heapq.heappush(h, (prio[b], b))
    return np.array(out, np.int32)


def mm_human(ctx: MMCtx, budget):
    """Deterministic single-pass priority-rule scheduling (one schedule per rule,
    at most `budget` rules): the best of LFT, LST, MSLK, MTS and GRPW, each
    decoded with the feasible-lookahead earliest-finish mode rule."""
    best = None
    cnt = 0
    for name, pr in human_rules(ctx.I).items():
        if cnt >= budget:
            break
        lst = _rule_list(ctx.I, pr)
        st, md, ms, ex = ctx.decode_look(lst)
        cnt += 1
        f = ctx.fitness(ms, ex)
        if best is None or f < best[0]:
            best = (f, st, md, ms, name)
    return best, cnt


# ─────────────────────────── exact CP-SAT model ───────────────────────────
def cp_model_mm(I, ub=None, hint=None):
    from ortools.sat.python import cp_model
    n = I.n
    H = ub if ub is not None else I.T
    m = cp_model.CpModel()
    S = [m.NewIntVar(int(I.es[a]), H, f"s{a}") for a in range(n)]
    X = [[m.NewBoolVar("") for _ in range(I.nm[a])] for a in range(n)]
    D = []
    for a in range(n):
        m.AddExactlyOne(X[a])
        ds = [int(I.durm[a, k]) for k in range(I.nm[a])]
        d = m.NewIntVar(min(ds), max(ds), "")
        m.Add(d == sum(ds[k] * X[a][k] for k in range(I.nm[a])))
        D.append(d)
    for a in range(n):
        for b in I.succ[a]:
            m.Add(S[b] >= S[a] + D[a])
    for r in range(I.R):
        ivs, dem = [], []
        for a in range(n):
            for k in range(I.nm[a]):
                q = int(I.rreq[a, k, r]); d = int(I.durm[a, k])
                if q > 0 and d > 0:
                    ivs.append(m.NewOptionalFixedSizeIntervalVar(S[a], d, X[a][k], ""))
                    dem.append(q)
        if ivs:
            m.AddCumulative(ivs, dem, int(I.rcap[r]))
    for kk in range(I.K):
        m.Add(sum(int(I.nreq[a, k, kk]) * X[a][k] for a in range(n) for k in range(I.nm[a])) <= int(I.ncap[kk]))
    C = S[n - 1]
    m.Minimize(C)
    if hint is not None:
        st, md = hint
        for a in range(n):
            m.AddHint(S[a], int(st[a]))
            for k in range(I.nm[a]):
                m.AddHint(X[a][k], int(md[a]) == k)
    return m, S, X, C


def cp_solve_mm(I, tl=10.0, workers=1, ub=None, hint=None, seed=0, deadline=None):
    from ortools.sat.python import cp_model
    import time as _time
    m, S, X, C = cp_model_mm(I, ub, hint)
    s = cp_model.CpSolver()
    if deadline is not None:          # equal-time protocol: model building counts against the budget
        tl = max(0.01, deadline - _time.time())
    s.parameters.max_time_in_seconds = tl
    s.parameters.num_workers = workers
    s.parameters.random_seed = seed
    r = s.Solve(m)
    status = s.StatusName(r)
    if r in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        st = np.array([s.Value(v) for v in S], np.int32)
        md = np.array([next(k for k in range(I.nm[a]) if s.Value(X[a][k])) for a in range(I.n)], np.int32)
        return dict(status=status, ms=int(s.Value(C)), lb=int(math.ceil(s.BestObjectiveBound() - 1e-6)),
                    st=st, md=md)
    return dict(status=status, ms=None, lb=None if r != cp_model.INFEASIBLE else -1, st=None, md=None)


@njit(cache=True)
def mm_sgs_partial(order, modes_in, fixed, fstart, durm, rreq, nreq, rcap, ncap, pptr, pidx, T, improve):
    """Activities with fixed[a] keep (fstart[a], modes_in[a]); the others (listed in
    `order`) are scheduled by the improving serial SGS."""
    n = durm.shape[0]
    R = rcap.shape[0]
    K = ncap.shape[0]
    modes = modes_in.copy()
    usage = np.zeros((T, R), np.int32)
    start = np.zeros(n, np.int32)
    dsel = np.zeros(n, np.int32)
    tot = np.zeros(K, np.int64)
    for a in range(n):
        for k in range(K):
            tot[k] += nreq[a, modes[a], k]
        if fixed[a]:
            start[a] = fstart[a]
            dsel[a] = durm[a, modes[a]]
            for tau in range(fstart[a], fstart[a] + dsel[a]):
                for r in range(R):
                    usage[tau, r] += rreq[a, modes[a], r]
    M = durm.shape[1]
    req1 = np.zeros((1, R), np.int32)
    for idx in range(order.shape[0]):
        a = order[idx]
        est = _est(start, dsel, a, pptr, pidx)
        m0 = modes[a]
        for r in range(R):
            req1[0, r] = rreq[a, m0, r]
        t0 = _place(usage, req1, rcap, 0, est, durm[a, m0], R)
        bm, bt, bf = m0, t0, t0 + durm[a, m0]
        if improve:
            ex0 = 0
            for k in range(K):
                if tot[k] > ncap[k]:
                    ex0 += tot[k] - ncap[k]
            for m in range(M):
                if m == m0 or durm[a, m] >= bf - est or nreq[a, m, 0] < 0:
                    continue
                ex = 0
                for k in range(K):
                    s = tot[k] - nreq[a, m0, k] + nreq[a, m, k]
                    if s > ncap[k]:
                        ex += s - ncap[k]
                if ex > ex0:
                    continue
                for r in range(R):
                    req1[0, r] = rreq[a, m, r]
                t = _place(usage, req1, rcap, 0, est, durm[a, m], R)
                if t + durm[a, m] < bf:
                    bm, bt, bf = m, t, t + durm[a, m]
            if bm != m0:
                for k in range(K):
                    tot[k] += nreq[a, bm, k] - nreq[a, m0, k]
                modes[a] = bm
        start[a] = bt
        dsel[a] = durm[a, bm]
        for tau in range(bt, bt + dsel[a]):
            for r in range(R):
                usage[tau, r] += rreq[a, bm, r]
    return start, modes


# ───────────────────────────── GNN policy ─────────────────────────────
def gnn_feature_inst(I, Rpad=4):
    """Single-mode surrogate used only for the GNN features: shortest-mode durations
    and the renewable requests of the shortest mode, padded to the trained width."""
    from bench_data import SMInst
    m0 = np.array([int(np.argmin(I.durm[a, :I.nm[a]])) for a in range(I.n)])
    req = I.rreq[np.arange(I.n), m0]
    R = I.R
    if R < Rpad:
        req = np.concatenate([req, np.zeros((I.n, Rpad - R), np.int32)], 1)
        cap = np.concatenate([I.rcap, np.ones(Rpad - R, np.int32)])
    else:
        req, cap = req[:, :Rpad], I.rcap[:Rpad]
    return SMInst(I.name, I.dmin, req, cap, I.succ)


def mm_gnn(ctx: MMCtx, net, budget, seed=0, stop_at=0, rate=None, tau=1.0, deadline=None, trace=None):
    """GNN policy (trained by PPO on single-mode J90): Plackett–Luce sampling of
    activity lists from the network scores; modes by the feasible-lookahead
    earliest-finish rule. Forward pass charged at the pure-SGS rate."""
    from baselines import pl_sample
    import time as _t
    fi = gnn_feature_inst(ctx.I)
    net.scores(fi)
    dts = []
    for _ in range(3):
        t = _t.perf_counter(); sc = net.scores(fi); dts.append(_t.perf_counter() - t)
    used = min(dts) * rate if rate else 0.0
    seed_numba(seed + 13)
    I = ctx.I
    best, k = None, 0
    while used + 1 <= budget:
        if deadline is not None and _t.time() > deadline:
            break
        lst = pl_sample(sc, I.pptr, I.pidx, I.sptr, I.sidx, tau, k == 0)
        st, md, ms, ex = ctx.decode_look(lst)
        used += 1; k += 1
        f = ctx.fitness(ms, ex)
        if best is None or f < best[0]:
            best = (f, st, md, ms)
            if trace is not None and ex == 0 and (not trace or ms < trace[-1][1]):
                trace.append((round(used), int(ms)))
            if f <= stop_at:
                break
    return best, used


def mm_rate(ctx: MMCtx, n=200, reps=5):
    """pure decoder throughput (schedules/s), max over repeats."""
    import time as _t
    I = ctx.I
    excl = np.zeros(I.n, np.bool_)
    lists = [biased_list(I.lf.astype(np.float64), I.pptr, I.pidx, I.sptr, I.sidx, 1.0, excl) for _ in range(n)]
    md = ctx.ref.copy()
    nr = np.maximum(ctx.nreq, 0)
    best = 0.0
    for _ in range(reps):
        t = _t.perf_counter()
        for l in lists:
            mm_sgs(l, md, I.durm, I.rreq, ctx.nreq, I.rcap, ctx.ncap, I.pptr, I.pidx, I.T, True)
        best = max(best, n / max(1e-6, _t.perf_counter() - t))
    return best
