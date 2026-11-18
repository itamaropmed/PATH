"""Parsers for the additional benchmark sets.

Single mode : Patterson / RanGen .rcp format (Patterson, RG30, RG300)
Multi mode  : PSPLIB .mm (j10..j30) and MMLIB .mm (MMLIB50, MMLIB100, MMLIB+)

Single-mode instances are returned as core.Instance-compatible objects, so the
existing kernels, SAGA, SA, GNN and PATH v4 run on them unchanged.
"""
from __future__ import annotations
import os
import numpy as np
from core import _csr, topo_order

DATA = os.environ.get("PB_DATA", os.path.expanduser("~/PATH_Benchmarks/benchmarks/pp/data"))


# ───────────────────────────── single mode ─────────────────────────────
class SMInst:
    """Same attributes as core.Instance, built from arrays."""
    def __init__(self, name, dur, req, cap, succ):
        n = len(dur)
        self.name, self.n, self.R = name, n, len(cap)
        self.dur = np.asarray(dur, np.int32)
        self.req = np.asarray(req, np.int32).reshape(n, len(cap))
        self.cap = np.asarray(cap, np.int32)
        self.succ = [list(s) for s in succ]
        pred = [[] for _ in range(n)]
        for a in range(n):
            for b in self.succ[a]:
                pred[b].append(a)
        self.pred = pred
        self.pptr, self.pidx = _csr(pred)
        self.sptr, self.sidx = _csr(self.succ)
        self.adj = np.zeros((n, n), np.bool_)
        for a in range(n):
            for b in self.succ[a]:
                self.adj[a, b] = True
        self.T = int(self.dur.sum()) + 1
        es = np.zeros(n, np.int32)
        topo = topo_order(n, pred)
        for a in topo:
            es[a] = max([es[p] + self.dur[p] for p in pred[a]], default=0)
        self.es = es
        self.lb0 = int(es[n - 1])
        lf = np.full(n, self.lb0, np.int32)
        for a in reversed(topo):
            if self.succ[a]:
                lf[a] = min(lf[b] - self.dur[b] for b in self.succ[a])
        self.lf = lf
        self.ls = lf - self.dur


def parse_rcp(path, name=None):
    tok = open(path).read().split()
    v = list(map(int, tok))
    n, R = v[0], v[1]
    cap = v[2:2 + R]
    k = 2 + R
    dur, req, succ = [], [], []
    for _ in range(n):
        d = v[k]; r = v[k + 1:k + 1 + R]; ns = v[k + 1 + R]
        s = [x - 1 for x in v[k + 2 + R:k + 2 + R + ns]]
        k += 2 + R + ns
        dur.append(d); req.append(r); succ.append(s)
    # some generators omit the sink's predecessors when n includes dummies: keep as is
    return SMInst(name or os.path.basename(path).replace(".rcp", ""), dur, req, cap, succ)


def sm_files(setname):
    if setname == "RG30":
        out = []
        for s in range(1, 6):
            d = f"{DATA}/RG30/Set {s}"
            out += [(f"{d}/{f}", f"RG30s{s}_{f[:-4]}") for f in sorted(os.listdir(d))]
        return out
    d = f"{DATA}/{setname}"
    return [(f"{d}/{f}", f[:-4]) for f in sorted(os.listdir(d)) if f.endswith(".rcp")]


# ───────────────────────────── multi mode ─────────────────────────────
class MMInst:
    """Multi-mode instance. Modes are padded to M per activity.
    durm[a,m], rreq[a,m,r] (renewable), nreq[a,m,k] (nonrenewable), nm[a] = #modes."""
    def __init__(self, name, modes, succ, rcap, ncap):
        n = len(modes)
        self.name, self.n = name, n
        self.R, self.K = len(rcap), len(ncap)
        self.rcap = np.asarray(rcap, np.int32)
        self.ncap = np.asarray(ncap, np.int64)
        self.succ = [list(s) for s in succ]
        self.set_modes(modes)
        pred = [[] for _ in range(n)]
        for a in range(n):
            for b in self.succ[a]:
                pred[b].append(a)
        self.pred = pred
        self.pptr, self.pidx = _csr(pred)
        self.sptr, self.sidx = _csr(self.succ)
        self.adj = np.zeros((n, n), np.bool_)
        for a in range(n):
            for b in self.succ[a]:
                self.adj[a, b] = True
        self.topo = topo_order(n, pred)
        self._cpm()

    def set_modes(self, modes):
        n = len(modes)
        self.modes = modes                       # list of lists of (dur, rreq tuple, nreq tuple)
        self.nm = np.array([len(m) for m in modes], np.int32)
        M = int(self.nm.max())
        self.M = M
        self.durm = np.zeros((n, M), np.int32)
        self.rreq = np.zeros((n, M, self.R), np.int32)
        self.nreq = np.zeros((n, M, max(1, self.K)), np.int64)
        for a, ml in enumerate(modes):
            for m, (d, rr, nr) in enumerate(ml):
                self.durm[a, m] = d
                self.rreq[a, m] = rr
                if self.K:
                    self.nreq[a, m, :self.K] = nr
            for m in range(len(ml), M):          # padding copies mode 0 (never selected)
                self.durm[a, m] = self.durm[a, 0]
                self.rreq[a, m] = self.rreq[a, 0]
                self.nreq[a, m] = self.nreq[a, 0]
        self.T = int(self.durm.max(axis=1).sum()) + 1

    def _cpm(self):
        n = self.n
        dmin = np.array([min(m[0] for m in ml) for ml in self.modes], np.int32)
        es = np.zeros(n, np.int32)
        for a in self.topo:
            es[a] = max([es[p] + dmin[p] for p in self.pred[a]], default=0)
        self.dmin, self.es = dmin, es
        self.lb0 = int(es[n - 1])                 # critical-path LB with shortest modes
        lf = np.full(n, self.lb0, np.int32)
        for a in reversed(self.topo):
            if self.succ[a]:
                lf[a] = min(lf[b] - dmin[b] for b in self.succ[a])
        self.lf = lf
        self.ls = lf - dmin
        self.T = int(self.durm.max(axis=1).sum()) + 1


def parse_mm(path, name=None):
    L = open(path).read().splitlines()
    def find(prefix):
        return next(i for i, l in enumerate(L) if l.replace(" ", "").upper().startswith(prefix))
    i = find("PRECEDENCERELATIONS")
    k = i + 2
    succ, nmodes = [], []
    while not L[k].strip().startswith("*"):
        p = L[k].split()
        if p:
            nmodes.append(int(p[1])); ns = int(p[2])
            succ.append([int(x) - 1 for x in p[3:3 + ns]])
        k += 1
    n = len(succ)
    i = find("REQUESTS/DURATIONS")
    hdr = L[i + 1].split()
    k = i + 2
    while L[k].strip().startswith("-"):
        k += 1
    # count R / N columns from header (R1 / "R 1" styles)
    h = " ".join(hdr[3:]).replace("R ", "R").replace("N ", "N").split()
    R = sum(1 for x in h if x.startswith("R"))
    K = sum(1 for x in h if x.startswith("N"))
    modes = [[] for _ in range(n)]
    a = -1
    while k < len(L) and not L[k].strip().startswith("*"):
        p = L[k].split()
        if not p:
            k += 1; continue
        v = list(map(int, p))
        if len(v) == 3 + R + K:
            a = v[0] - 1; v = v[1:]
        d = v[1]; rr = tuple(v[2:2 + R]); nr = tuple(v[2 + R:2 + R + K])
        modes[a].append((d, rr, nr))
        k += 1
    i = next(j for j, l in enumerate(L) if l.replace(" ", "").upper().startswith("RESOURCEAVAILABILITIES"))
    j = i + 1
    while not any(ch.isdigit() for ch in L[j]) or L[j].strip().startswith("R"):
        j += 1
    caps = list(map(int, L[j].split()))
    assert all(len(m) == nmodes[q] for q, m in enumerate(modes)), path
    return MMInst(name or os.path.basename(path).replace(".mm", ""), modes, succ,
                  caps[:R], caps[R:R + K])


def mm_files(setname):
    if setname.startswith("j") and setname.endswith("mm"):
        d = f"{DATA}/PSPLIB/{setname}"
    else:
        d = f"{DATA}/{setname}"
    return [(f"{d}/{f}", f[:-3]) for f in sorted(os.listdir(d)) if f.endswith(".mm")]


# ─────────────────────── mode-reduction preprocessing ───────────────────────
def reduce_modes(inst: MMInst):
    """Sprecher, Hartmann & Drexl (1997) preprocessing, applied identically for
    every method: (1) remove non-executable modes, (2) remove inefficient modes,
    (3) remove redundant nonrenewable resources; repeat until stable.
    Returns (reduced instance or None if infeasible w.r.t. nonrenewables, stats)."""
    modes = [list(m) for m in inst.modes]
    rcap, ncap = inst.rcap.copy(), inst.ncap.copy()
    keepK = list(range(inst.K))
    removed = dict(nonexec=0, ineff=0, redundantN=0)
    changed = True
    while changed:
        changed = False
        # (1) non-executable: renewable req above capacity, or nonrenewable req that cannot
        #     fit together with the minimum requirement of all other activities
        minN = [np.array([min(m[2][k] for m in ml) for ml in modes]) for k in keepK] if keepK else []
        for a in range(len(modes)):
            new = []
            for (d, rr, nr) in modes[a]:
                bad = any(rr[r] > rcap[r] for r in range(len(rcap)))
                for kk, k in enumerate(keepK):
                    if nr[k] + (minN[kk].sum() - minN[kk][a]) > ncap[k]:
                        bad = True
                if not bad:
                    new.append((d, rr, nr))
            if not new:
                return None, removed
            if len(new) < len(modes[a]):
                removed["nonexec"] += len(modes[a]) - len(new); modes[a] = new; changed = True
        # (2) inefficient: another mode with duration <= and all requests <=
        for a in range(len(modes)):
            ml = modes[a]
            keep = []
            for i, (d, rr, nr) in enumerate(ml):
                dom = False
                for j, (d2, rr2, nr2) in enumerate(ml):
                    if j == i:
                        continue
                    le = d2 <= d and all(x <= y for x, y in zip(rr2, rr)) and \
                        all(nr2[k] <= nr[k] for k in keepK)
                    strict = (d2, rr2, tuple(nr2[k] for k in keepK)) != (d, rr, tuple(nr[k] for k in keepK))
                    if le and (strict or j < i):
                        dom = True; break
                if not dom:
                    keep.append((d, rr, nr))
            if len(keep) < len(ml):
                removed["ineff"] += len(ml) - len(keep); modes[a] = keep; changed = True
        # (3) redundant nonrenewable: sum of maximum requests fits the capacity
        for k in list(keepK):
            if sum(max(m[2][k] for m in ml) for ml in modes) <= ncap[k]:
                keepK.remove(k); removed["redundantN"] += 1; changed = True
    newmodes = [[(d, rr, tuple(nr[k] for k in keepK)) for (d, rr, nr) in ml] for ml in modes]
    out = MMInst(inst.name, newmodes, inst.succ, rcap, [ncap[k] for k in keepK])
    return out, removed
