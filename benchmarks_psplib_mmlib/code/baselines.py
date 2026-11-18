"""Additional baselines under the Kolisch–Hartmann schedule-count protocol.

1. Bouleimen & Lecocq (2003) simulated annealing — activity list + serial SGS
   (as classified in Kolisch & Hartmann 2006). Neighbourhood: shift one activity
   to a random position between its last predecessor and first successor.
   Reimplementation: T0 calibrated from sampled uphill moves (acceptance 0.5),
   chains of length n, geometric cooling alpha=0.9, reheating from the best
   solution when T < 1e-3·T0. Every neighbour evaluation counts as one schedule.

2. GNN policy — a graph neural network over the precedence graph outputs a
   score per activity; a schedule is built by Plackett–Luce sampling among
   eligible activities (precedence-feasible list) decoded by the serial SGS.
   Trained with PPO on J90 only (never on J30/J60/J120). At test time it samples
   up to B schedules (first one greedy); the single GNN forward pass is charged
   at the instance's pure-SGS rate, like PATH's CP-SAT time.
"""
from __future__ import annotations
import math, time
import numpy as np
from numba import njit
from core import serial_sgs, makespan, seed_numba


# ───────────────────────── Bouleimen & Lecocq SA ─────────────────────────
@njit(cache=True)
def _shift(lst, pos, i, j):
    """move element at position i to position j (in place), updating pos."""
    a = lst[i]
    if i < j:
        for k in range(i, j):
            lst[k] = lst[k + 1]; pos[lst[k]] = k
    else:
        for k in range(i, j, -1):
            lst[k] = lst[k - 1]; pos[lst[k]] = k
    lst[j] = a; pos[a] = j


@njit(cache=True)
def _range(lst, pos, a, pptr, pidx, sptr, sidx, n):
    lo = 0
    for q in range(pptr[a], pptr[a + 1]):
        p = pos[pidx[q]] + 1
        if p > lo:
            lo = p
    hi = n - 1
    for q in range(sptr[a], sptr[a + 1]):
        p = pos[sidx[q]] - 1
        if p < hi:
            hi = p
    return lo, hi


@njit(cache=True)
def sa_bl_kernel(lst0, dur, req, cap, pptr, pidx, sptr, sidx, T, budget, stop_at,
                 alpha, n_calib, tr_c, tr_m):
    n = lst0.shape[0]
    cur = lst0.copy()
    pos = np.empty(n, np.int32)
    for k in range(n):
        pos[cur[k]] = k
    st = serial_sgs(cur, dur, req, cap, pptr, pidx, T)
    cnt = 1
    cur_ms = makespan(st, dur)
    best_ms = cur_ms
    best_st = st.copy()
    ntr = 0
    tr_c[0] = cnt; tr_m[0] = best_ms; ntr = 1
    # calibrate T0 from uphill moves (counted)
    up = 0.0; nu = 0
    for _ in range(n_calib):
        if cnt >= budget:
            break
        i = np.random.randint(1, n - 1)
        a = cur[i]
        lo, hi = _range(cur, pos, a, pptr, pidx, sptr, sidx, n)
        if hi <= lo:
            continue
        j = np.random.randint(lo, hi + 1)
        if j == i:
            continue
        _shift(cur, pos, i, j)
        s2 = serial_sgs(cur, dur, req, cap, pptr, pidx, T); cnt += 1
        m2 = makespan(s2, dur)
        if m2 > cur_ms:
            up += m2 - cur_ms; nu += 1
        if m2 < best_ms:
            best_ms = m2; best_st = s2.copy()
            if ntr < tr_c.shape[0]:
                tr_c[ntr] = cnt; tr_m[ntr] = m2; ntr += 1
        _shift(cur, pos, j, i)            # undo (calibration only)
    T0 = (up / nu) / math.log(2.0) if nu > 0 else 1.0
    temp = T0
    L = n
    best_lst = cur.copy()
    fails = 0
    while cnt < budget and best_ms > stop_at:
        if fails > 1000 * n:             # no movable activity (fully serial network): stop
            break
        for _ in range(L):
            if cnt >= budget:
                break
            i = np.random.randint(1, n - 1)
            a = cur[i]
            lo, hi = _range(cur, pos, a, pptr, pidx, sptr, sidx, n)
            if hi <= lo:
                fails += 1
                continue
            j = np.random.randint(lo, hi + 1)
            if j == i:
                fails += 1
                continue
            fails = 0
            _shift(cur, pos, i, j)
            s2 = serial_sgs(cur, dur, req, cap, pptr, pidx, T); cnt += 1
            m2 = makespan(s2, dur)
            d = m2 - cur_ms
            if d <= 0 or np.random.random() < math.exp(-d / temp):
                cur_ms = m2
                if m2 < best_ms:
                    best_ms = m2; best_st = s2.copy(); best_lst = cur.copy()
                    if ntr < tr_c.shape[0]:
                        tr_c[ntr] = cnt; tr_m[ntr] = m2; ntr += 1
            else:
                _shift(cur, pos, j, i)
        temp *= alpha
        if temp < 1e-3 * T0:                # reheat from the best solution
            temp = T0
            cur = best_lst.copy()
            for k in range(n):
                pos[cur[k]] = k
            cur_ms = best_ms
    return best_st, best_ms, cnt, ntr


def lft_list(inst):
    """deterministic LFT priority list (precedence-feasible), ties by index"""
    indeg = [len(p) for p in inst.pred]
    import heapq
    h = [(int(inst.lf[a]), a) for a in range(inst.n) if indeg[a] == 0]
    heapq.heapify(h); out = []
    while h:
        _, a = heapq.heappop(h); out.append(a)
        for b in inst.succ[a]:
            indeg[b] -= 1
            if indeg[b] == 0:
                heapq.heappush(h, (int(inst.lf[b]), b))
    return np.array(out, np.int32)


def sa_bl(inst, budget, seed=0, stop_at=0, alpha=0.9, trace=None, lst0=None):
    seed_numba(seed + 7)
    tc = np.zeros(4096, np.int64); tm = np.zeros(4096, np.int64)
    st, ms, cnt, ntr = sa_bl_kernel(lft_list(inst) if lst0 is None else np.asarray(lst0, np.int32), inst.dur, inst.req, inst.cap, inst.pptr,
                               inst.pidx, inst.sptr, inst.sidx, inst.T, budget, stop_at,
                               alpha, min(50, max(1, budget // 20)), tc, tm)
    if trace is not None:
        trace.extend((int(tc[k]), int(tm[k])) for k in range(ntr))
    return st, int(ms), int(cnt)


# ───────────────────────────── GNN policy ─────────────────────────────
@njit(cache=True)
def pl_sample(scores, pptr, pidx, sptr, sidx, tau, greedy):
    """Plackett–Luce sampling of a precedence-feasible list from activity scores."""
    n = scores.shape[0]
    npred = np.zeros(n, np.int32)
    for a in range(n):
        npred[a] = pptr[a + 1] - pptr[a]
    elig = np.zeros(n, np.bool_)
    for a in range(n):
        if npred[a] == 0:
            elig[a] = True
    out = np.empty(n, np.int32)
    w = np.empty(n)
    for k in range(n):
        mx = -1e18
        for a in range(n):
            if elig[a] and scores[a] > mx:
                mx = scores[a]
        pick = -1
        if greedy:
            for a in range(n):
                if elig[a] and scores[a] == mx:
                    pick = a; break
        else:
            tot = 0.0
            for a in range(n):
                w[a] = math.exp((scores[a] - mx) / tau) if elig[a] else 0.0
                tot += w[a]
            u = np.random.random() * tot; acc = 0.0
            for a in range(n):
                if elig[a]:
                    acc += w[a]; pick = a
                    if acc >= u:
                        break
        out[k] = pick
        elig[pick] = False
        for q in range(sptr[pick], sptr[pick + 1]):
            b = sidx[q]
            npred[b] -= 1
            if npred[b] == 0:
                elig[b] = True
    return out


def node_features(inst):
    n = inst.n
    lb = max(1, inst.lb0)
    nsucc_tot = np.zeros(n)
    from core import topo_order
    reach = [set() for _ in range(n)]
    for a in reversed(topo_order(n, inst.pred)):
        for b in inst.succ[a]:
            reach[a] |= reach[b] | {b}
        nsucc_tot[a] = len(reach[a])
    R = inst.R
    f = np.zeros((n, 8 + R), np.float32)
    f[:, 0] = inst.dur / max(1, inst.dur.max())
    f[:, 1] = inst.es / lb
    f[:, 2] = inst.lf / lb
    f[:, 3] = (inst.ls - inst.es) / lb
    f[:, 4] = nsucc_tot / n
    f[:, 5] = [len(s) / 3.0 for s in inst.succ]
    f[:, 6] = [len(p) / 3.0 for p in inst.pred]
    f[:, 7] = (inst.dur == 0)
    f[:, 8:8 + R] = inst.req / np.maximum(1, inst.cap)[None, :]
    return f


def build_gnn(in_dim, hid=64, layers=3):
    import torch, torch.nn as nn

    class GNN(nn.Module):
        def __init__(s):
            super().__init__()
            s.inp = nn.Linear(in_dim, hid)
            s.ws = nn.ModuleList([nn.Linear(hid, hid) for _ in range(layers)])
            s.wp = nn.ModuleList([nn.Linear(hid, hid, bias=False) for _ in range(layers)])
            s.wc = nn.ModuleList([nn.Linear(hid, hid, bias=False) for _ in range(layers)])
            s.out = nn.Sequential(nn.Linear(hid, hid), nn.ReLU(), nn.Linear(hid, 1))

        def forward(s, x, Ap, As):            # Ap/As: row-normalised pred/succ adjacency
            h = torch.relu(s.inp(x))
            for ws, wp, wc in zip(s.ws, s.wp, s.wc):
                h = torch.relu(ws(h) + wp(Ap @ h) + wc(As @ h)) + h
            return s.out(h).squeeze(-1)
    return GNN()


def graph_tensors(inst):
    import torch
    n = inst.n
    Ap = np.zeros((n, n), np.float32); As = np.zeros((n, n), np.float32)
    for b in range(n):
        for a in inst.pred[b]:
            Ap[b, a] = 1.0; As[a, b] = 1.0
    Ap /= np.maximum(1, Ap.sum(1, keepdims=True)); As /= np.maximum(1, As.sum(1, keepdims=True))
    return (torch.tensor(node_features(inst)), torch.tensor(Ap), torch.tensor(As))


def gnn_run(model, inst, budget, seed=0, stop_at=0, rate=None, tau=1.0):
    """Sample up to `budget` schedules from the policy (strict schedule budget)."""
    import torch
    t = time.perf_counter()
    with torch.no_grad():
        x, Ap, As = graph_tensors(inst)
        sc = model(x, Ap, As).double().numpy()
    used = (time.perf_counter() - t) * rate if rate else 0.0     # forward pass charged
    seed_numba(seed + 13)
    best_ms, best_st = 10 ** 9, None
    k = 0
    while used + 1 <= budget:
        lst = pl_sample(sc, inst.pptr, inst.pidx, inst.sptr, inst.sidx, tau, k == 0)
        st = serial_sgs(lst, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
        used += 1; k += 1
        ms = int(makespan(st, inst.dur))
        if ms < best_ms:
            best_ms, best_st = ms, st
            if ms <= stop_at:
                break
    if best_st is None:      # forward pass alone exceeded a tiny budget: greedy fallback not allowed
        lst = pl_sample(sc, inst.pptr, inst.pidx, inst.sptr, inst.sidx, tau, True)
        best_st = serial_sgs(lst, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
        best_ms = int(makespan(best_st, inst.dur)); used += 1
    return best_st, best_ms, used


class GNNNumpy:
    """NumPy forward pass of the trained GNN (identical to the torch model)."""
    def __init__(self, path='gnn_policy.npz'):
        self.w = dict(np.load(path))
        self.L = len([k for k in self.w if k.startswith('ws.') and k.endswith('.weight')])

    def scores(self, inst):
        w = self.w
        x = node_features(inst).astype(np.float64)
        n = inst.n
        Ap = np.zeros((n, n)); As = np.zeros((n, n))
        for b in range(n):
            for a in inst.pred[b]:
                Ap[b, a] = 1.0; As[a, b] = 1.0
        Ap /= np.maximum(1, Ap.sum(1, keepdims=True)); As /= np.maximum(1, As.sum(1, keepdims=True))
        relu = lambda z: np.maximum(z, 0)
        h = relu(x @ w['inp.weight'].T + w['inp.bias'])
        for l in range(self.L):
            h = relu(h @ w[f'ws.{l}.weight'].T + w[f'ws.{l}.bias'] + (Ap @ h) @ w[f'wp.{l}.weight'].T
                     + (As @ h) @ w[f'wc.{l}.weight'].T) + h
        z = relu(h @ w['out.0.weight'].T + w['out.0.bias'])
        return (z @ w['out.2.weight'].T + w['out.2.bias']).ravel()


def gnn_run_np(net, inst, budget, seed=0, stop_at=0, rate=None, tau=1.0, trace=None, deadline=None):
    net.scores(inst)                      # warm-up call (library start-up), not charged
    dts = []
    for _ in range(3):                    # charge the minimum of 3 timings (robust to OS jitter;
        t = time.perf_counter()           # generous to the GNN, i.e. conservative for PATH)
        sc = net.scores(inst)
        dts.append(time.perf_counter() - t)
    used = min(dts) * rate if rate else 0.0
    seed_numba(seed + 13)
    best_ms, best_st, k = 10 ** 9, None, 0
    while used + 1 <= budget:
        if deadline is not None and k > 0 and time.time() > deadline:
            break
        lst = pl_sample(sc, inst.pptr, inst.pidx, inst.sptr, inst.sidx, tau, k == 0)
        st = serial_sgs(lst, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
        used += 1; k += 1
        ms = int(makespan(st, inst.dur))
        if ms < best_ms:
            best_ms, best_st = ms, st
            if trace is not None:
                trace.append((round(used), ms))
            if ms <= stop_at:
                break
    return best_st, best_ms, used
