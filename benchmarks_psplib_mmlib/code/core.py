"""RCPSP core: PSPLIB parser + fast numba kernels (serial/parallel SGS, FBI,
biased sampling, Hartmann activity-list operators)."""
from __future__ import annotations
import re
import numpy as np
from numba import njit


# ─────────────────────────── parser ────────────────────────────
class Instance:
    def __init__(self, path):
        txt = open(path).read().splitlines()
        i = next(k for k, l in enumerate(txt) if l.startswith("PRECEDENCE RELATIONS"))
        succ = []
        k = i + 2
        while not txt[k].startswith("*"):
            p = txt[k].split()
            ns = int(p[2])
            succ.append([int(x) - 1 for x in p[3:3 + ns]])
            k += 1
        n = len(succ)
        i = next(k for k, l in enumerate(txt) if l.startswith("REQUESTS/DURATIONS"))
        k = i + 3
        dur, req = [], []
        while not txt[k].startswith("*"):
            p = [int(x) for x in txt[k].split()]
            dur.append(p[2]); req.append(p[3:])
            k += 1
        i = next(k for k, l in enumerate(txt) if l.startswith("RESOURCEAVAILABILITIES"))
        cap = [int(x) for x in txt[i + 2].split()]
        self.name = path.split("/")[-1].replace(".sm", "")
        self.n = n
        self.R = len(cap)
        self.dur = np.array(dur, np.int32)
        self.req = np.array(req, np.int32)
        self.cap = np.array(cap, np.int32)
        self.succ = succ
        pred = [[] for _ in range(n)]
        for a in range(n):
            for b in succ[a]:
                pred[b].append(a)
        self.pred = pred
        self.pptr, self.pidx = _csr(pred)
        self.sptr, self.sidx = _csr(succ)
        self.adj = np.zeros((n, n), np.bool_)
        for a in range(n):
            for b in succ[a]:
                self.adj[a, b] = True
        self.T = int(self.dur.sum()) + 1
        # CPM
        es = np.zeros(n, np.int32)
        for a in topo_order(n, pred):
            es[a] = max([es[p] + self.dur[p] for p in pred[a]], default=0)
        self.es = es
        self.lb0 = int(es[n - 1])
        lf = np.full(n, self.lb0, np.int32)
        for a in reversed(topo_order(n, pred)):
            if succ[a]:
                lf[a] = min(lf[b] - self.dur[b] for b in succ[a])
        self.lf = lf
        self.ls = lf - self.dur


def _csr(lists):
    ptr = np.zeros(len(lists) + 1, np.int32)
    for i, l in enumerate(lists):
        ptr[i + 1] = ptr[i] + len(l)
    idx = np.array([x for l in lists for x in l], np.int32) if ptr[-1] else np.zeros(0, np.int32)
    return ptr, idx


def topo_order(n, pred):
    indeg = [len(p) for p in pred]
    succ = [[] for _ in range(n)]
    for b in range(n):
        for a in pred[b]:
            succ[a].append(b)
    st = [a for a in range(n) if indeg[a] == 0]
    out = []
    while st:
        a = st.pop()
        out.append(a)
        for b in succ[a]:
            indeg[b] -= 1
            if indeg[b] == 0:
                st.append(b)
    return out


# ─────────────────────────── kernels ───────────────────────────
@njit(cache=True)
def _fits(usage, req, cap, a, t, d, R):
    for tau in range(t, t + d):
        for r in range(R):
            if usage[tau, r] + req[a, r] > cap[r]:
                return tau
    return -1


@njit(cache=True)
def serial_sgs(order, dur, req, cap, pptr, pidx, T):
    n = dur.shape[0]
    R = cap.shape[0]
    usage = np.zeros((T, R), np.int32)
    start = np.zeros(n, np.int32)
    for k in range(order.shape[0]):
        a = order[k]
        est = 0
        for q in range(pptr[a], pptr[a + 1]):
            p = pidx[q]
            f = start[p] + dur[p]
            if f > est:
                est = f
        d = dur[a]
        t = est
        while True:
            bad = _fits(usage, req, cap, a, t, d, R)
            if bad < 0:
                break
            t = bad + 1
        start[a] = t
        for tau in range(t, t + d):
            for r in range(R):
                usage[tau, r] += req[a, r]
    return start


@njit(cache=True)
def serial_sgs_partial(order, fixed, fstart, dur, req, cap, pptr, pidx, T):
    """Activities with fixed[a] keep fstart[a]; the rest are scheduled by the
    serial SGS in `order` (which lists only the non-fixed activities)."""
    n = dur.shape[0]
    R = cap.shape[0]
    usage = np.zeros((T, R), np.int32)
    start = np.zeros(n, np.int32)
    for a in range(n):
        if fixed[a]:
            start[a] = fstart[a]
            for tau in range(fstart[a], fstart[a] + dur[a]):
                for r in range(R):
                    usage[tau, r] += req[a, r]
    for k in range(order.shape[0]):
        a = order[k]
        est = 0
        for q in range(pptr[a], pptr[a + 1]):
            p = pidx[q]
            f = start[p] + dur[p]
            if f > est:
                est = f
        d = dur[a]
        t = est
        while True:
            bad = _fits(usage, req, cap, a, t, d, R)
            if bad < 0:
                break
            t = bad + 1
        start[a] = t
        for tau in range(t, t + d):
            for r in range(R):
                usage[tau, r] += req[a, r]
    return start


@njit(cache=True)
def parallel_sgs(order, dur, req, cap, pptr, pidx, T):
    n = dur.shape[0]
    R = cap.shape[0]
    rank = np.empty(n, np.int32)
    for k in range(n):
        rank[order[k]] = k
    usage = np.zeros((T, R), np.int32)
    start = np.zeros(n, np.int32)
    done = np.zeros(n, np.bool_)
    nd = 0
    t = 0
    elig = np.empty(n, np.int32)
    while nd < n:
        ne = 0
        for a in range(n):
            if done[a]:
                continue
            ok = True
            for q in range(pptr[a], pptr[a + 1]):
                p = pidx[q]
                if (not done[p]) or start[p] + dur[p] > t:
                    ok = False
                    break
            if ok:
                elig[ne] = a
                ne += 1
        # sort eligible by rank (insertion sort, tiny)
        for i in range(1, ne):
            x = elig[i]
            j = i - 1
            while j >= 0 and rank[elig[j]] > rank[x]:
                elig[j + 1] = elig[j]
                j -= 1
            elig[j + 1] = x
        for i in range(ne):
            a = elig[i]
            if _fits(usage, req, cap, a, t, dur[a], R) < 0:
                start[a] = t
                done[a] = True
                nd += 1
                for tau in range(t, t + dur[a]):
                    for r in range(R):
                        usage[tau, r] += req[a, r]
        # next decision point
        nt = 1 << 30
        for a in range(n):
            if done[a]:
                f = start[a] + dur[a]
                if f > t and f < nt:
                    nt = f
        if nt == (1 << 30):
            nt = t + 1
        t = nt
    return start


@njit(cache=True)
def makespan(start, dur):
    m = 0
    for a in range(start.shape[0]):
        f = start[a] + dur[a]
        if f > m:
            m = f
    return m


@njit(cache=True)
def _argsort_key(key):
    return np.argsort(key, kind="mergesort").astype(np.int32)


@njit(cache=True)
def fbi(start, dur, req, cap, pptr, pidx, sptr, sidx, T, max_iter):
    """Forward–backward improvement (justification). Returns (start, n_sgs)."""
    n = dur.shape[0]
    best = start.copy()
    bm = makespan(best, dur)
    cnt = 0
    for it in range(max_iter):
        # backward pass: right-justify (serial SGS on reversed network)
        fin = best + dur
        key = np.empty(n, np.int64)
        for a in range(n):
            key[a] = -(fin[a] * 4096 + best[a])
        order = _argsort_key(key)
        rs = serial_sgs(order, dur, req, cap, sptr, sidx, T)
        cnt += 1
        mb = makespan(rs, dur)
        bstart = np.empty(n, np.int32)
        for a in range(n):
            bstart[a] = mb - (rs[a] + dur[a])
        # forward pass: left-justify by increasing start of backward schedule
        for a in range(n):
            key[a] = bstart[a] * 4096 + (bstart[a] + dur[a])
        order = _argsort_key(key)
        fs = serial_sgs(order, dur, req, cap, pptr, pidx, T)
        cnt += 1
        m = makespan(fs, dur)
        if m < bm:
            bm = m
            best = fs
        else:
            break
    return best, cnt


@njit(cache=True)
def biased_list(prio, pptr, pidx, sptr, sidx, alpha, excl):
    """Regret-based biased random sampling (lower prio = better).
    Activities with excl[a] are treated as already done and omitted."""
    n = prio.shape[0]
    npred = np.zeros(n, np.int32)
    for a in range(n):
        for q in range(pptr[a], pptr[a + 1]):
            if not excl[pidx[q]]:
                npred[a] += 1
    left = 0
    for a in range(n):
        if not excl[a]:
            left += 1
    out = np.empty(left, np.int32)
    elig = np.zeros(n, np.bool_)
    for a in range(n):
        if (not excl[a]) and npred[a] == 0:
            elig[a] = True
    w = np.empty(n, np.float64)
    for k in range(left):
        mx = -1e18
        for a in range(n):
            if elig[a] and prio[a] > mx:
                mx = prio[a]
        tot = 0.0
        for a in range(n):
            if elig[a]:
                w[a] = (mx - prio[a] + 1.0) ** alpha
                tot += w[a]
            else:
                w[a] = 0.0
        u = np.random.random() * tot
        acc = 0.0
        pick = -1
        for a in range(n):
            if elig[a]:
                acc += w[a]
                pick = a
                if acc >= u:
                    break
        out[k] = pick
        elig[pick] = False
        for q in range(sptr[pick], sptr[pick + 1]):
            b = sidx[q]
            if not excl[b]:
                npred[b] -= 1
                if npred[b] == 0:
                    elig[b] = True
    return out


@njit(cache=True)
def crossover2(mo, fa):
    """Hartmann two-point crossover for activity lists."""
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
    return child


@njit(cache=True)
def mutate_swap(lst, adj, p):
    n = lst.shape[0]
    out = lst.copy()
    for i in range(n - 1):
        if np.random.random() < p:
            a = out[i]; b = out[i + 1]
            if not adj[a, b]:
                out[i] = b; out[i + 1] = a
    return out


@njit(cache=True)
def seed_numba(s):
    np.random.seed(s)


@njit(cache=True)
def list_from_schedule(start, dur):
    n = start.shape[0]
    key = np.empty(n, np.int64)
    for a in range(n):
        key[a] = start[a] * 4096 + (start[a] + dur[a])
    return _argsort_key(key)


def check_feasible(inst: Instance, start) -> bool:
    for a in range(inst.n):
        for b in inst.succ[a]:
            if start[b] < start[a] + inst.dur[a]:
                return False
    T = int(max(start + inst.dur)) + 1
    use = np.zeros((T, inst.R), np.int64)
    for a in range(inst.n):
        use[start[a]:start[a] + inst.dur[a]] += inst.req[a]
    return bool((use <= inst.cap).all())
