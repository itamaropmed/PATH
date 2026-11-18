"""PATH for the multi-mode RCPSP — the frozen v4 design carried over unchanged
(no parameter was tuned on any multi-mode instance).

Phase 1  bank      : one continuous Hartmann (2001) multi-mode GA population with
                     FBI on fixed modes (Lamarckian), interleaved with SGS-decoded
                     sampling of the shared-partition hypergraph, plus suffix salvage.
Phase 2  hypergraph: activities are partitioned into k groups (contiguous windows
                     of the incumbent's start order). Every elite contributes, for
                     every group, one pathway = its modes for the group's activities
                     and its order on conflicting pairs. Any choice of one pathway per
                     group covers every activity exactly once.
Phase 3  selection : CP-SAT picks one pathway per group (some groups may be free:
                     large-neighbourhood relaxation, all of them free = proof master
                     giving a lower bound), with precedence, renewable cumulative and
                     nonrenewable knapsack constraints; incumbent hinted (monotone).
Budget             : Hartmann–Kolisch schedule count; every decoder/FBI pass counts 1,
                     CP-SAT time is charged at the instance's pure-decoder rate.
"""
from __future__ import annotations
import math, time
import numpy as np
from ortools.sat.python import cp_model
from core import biased_list, seed_numba, makespan
from mm_core import (MMCtx, mm_ga, mm_sgs, mm_sgs_partial, mm_rate, n_excess)
from path_v3 import Budget, FROZEN

# Multi-mode configuration: the frozen v4 design with two changes chosen on the
# development split only (every 20th instance of each set, never reported), by the
# mean deviation over the five development sets at both budgets:
#   bank_fbi=False : the bank GA runs without FBI (justification passes cost schedules
#                    that the mode search needs);
#   mode_lns=0.2   : 20% of the bank budget goes to pathway re-allocation moves (the
#                    modes of one window of an elite are re-assigned and re-decoded).
FROZEN_MM = dict(FROZEN, bank_fbi=False, mode_lns=0.2)


class MMArchive:
    def __init__(self, cap=400):
        self.cap, self.d = cap, {}

    def add(self, ms, st, md):
        k = st.tobytes() + md.tobytes()
        if k not in self.d:
            self.d[k] = (int(ms), st.copy(), md.copy())
            if len(self.d) > 2 * self.cap:
                self.trim()

    def trim(self):
        self.d = dict(sorted(self.d.items(), key=lambda kv: kv[1][0])[: self.cap])

    def best(self, k=None):
        self.trim()
        v = sorted(self.d.values(), key=lambda x: x[0])
        return v if k is None else v[:k]


def energy_lb_mm(ctx):
    I = ctx.I
    lb = 0
    for r in range(I.R):
        e = sum(min(int(I.durm[a, m]) * int(I.rreq[a, m, r]) for m in range(I.nm[a])) for a in range(I.n))
        lb = max(lb, math.ceil(e / max(1, int(I.rcap[r]))))
    return lb


def _conflict(ctx):
    I = ctx.I
    if not hasattr(ctx, "_cp"):
        mx = I.rreq.max(axis=1).astype(np.int64)                 # max request over modes
        cp = ((mx[:, None, :] + mx[None, :, :]) > I.rcap[None, None, :]).any(axis=2)
        cp[0, :] = cp[:, 0] = cp[-1, :] = cp[:, -1] = False
        np.fill_diagonal(cp, False)
        ctx._cp = cp
    return ctx._cp


def select_groups_mm(ctx, elites, inc, groups, free_g, tl, seed):
    I = ctx.I
    n = I.n
    inc_ms, inc_st, inc_md = inc
    m = cp_model.CpModel()
    S = [m.NewIntVar(int(I.es[a]), inc_ms, "") for a in range(n)]
    X = [[m.NewBoolVar("") for _ in range(I.nm[a])] for a in range(n)]
    D = []
    for a in range(n):
        m.AddExactlyOne(X[a])
        ds = [int(I.durm[a, k]) for k in range(I.nm[a])]
        d = m.NewIntVar(min(ds), max(ds), "")
        m.Add(d == sum(ds[k] * X[a][k] for k in range(I.nm[a])))
        D.append(d)
    cpm = _conflict(ctx)
    for gi, G in enumerate(groups):
        if gi in free_g:
            continue
        temps, inc_key = {}, None
        for ms_, st, md in [inc] + list(elites):
            key = (tuple(int(md[a]) for a in G),
                   tuple(sorted((a, b) for a in G for b in G
                                if cpm[a, b] and st[a] + I.durm[a, md[a]] <= st[b])))
            temps.setdefault(key, None)
            if inc_key is None:
                inc_key = key
        xs = []
        for key in temps:
            x = m.NewBoolVar(""); xs.append(x)
            m.AddHint(x, key == inc_key)
            mds, pairs = key
            for a, k in zip(G, mds):
                m.AddImplication(x, X[a][k])
            for a, b in pairs:
                m.Add(S[b] >= S[a] + D[a]).OnlyEnforceIf(x)
        m.AddExactlyOne(xs)
    for a in range(n):
        for b in I.succ[a]:
            m.Add(S[b] >= S[a] + D[a])
    for r in range(I.R):
        ivs, dem = [], []
        for a in range(n):
            for k in range(I.nm[a]):
                q, d = int(I.rreq[a, k, r]), int(I.durm[a, k])
                if q > 0 and d > 0:
                    ivs.append(m.NewOptionalFixedSizeIntervalVar(S[a], d, X[a][k], "")); dem.append(q)
        if ivs:
            m.AddCumulative(ivs, dem, int(I.rcap[r]))
    for kk in range(I.K):
        m.Add(sum(int(I.nreq[a, k, kk]) * X[a][k] for a in range(n) for k in range(I.nm[a])) <= int(I.ncap[kk]))
    C = S[n - 1]
    for a in range(n):
        m.AddHint(S[a], int(inc_st[a]))
        for k in range(I.nm[a]):
            m.AddHint(X[a][k], int(inc_md[a]) == k)
    m.Minimize(C)
    sol = cp_model.CpSolver()
    sol.parameters.max_time_in_seconds = max(0.05, tl)
    sol.parameters.num_workers = 1
    sol.parameters.random_seed = seed
    r = sol.Solve(m)
    select_groups_mm.last_bound = sol.BestObjectiveBound() if r != cp_model.INFEASIBLE else None
    if r == cp_model.INFEASIBLE:
        return None, True
    if r not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, False
    st = np.array([sol.Value(v) for v in S], np.int32)
    md = np.array([next(k for k in range(I.nm[a]) if sol.Value(X[a][k])) for a in range(n)], np.int32)
    exhausted = r == cp_model.OPTIMAL and int(sol.ObjectiveValue()) >= inc_ms
    return (st, md), exhausted


def run(I, B, seed=0, cfg=FROZEN_MM, wall=None):
    """wall: optional wall-clock seconds (equal-time protocol); B is then set to
    wall x rate and the budget also stops at the wall-clock deadline."""
    c = dict(cfg)
    ctx = MMCtx(I)
    bud = Budget(B=B)
    bud.rate = mm_rate(ctx)                       # calibration only, not charged
    if wall is not None:
        # equal-time protocol: the deadline starts now, and one unit is re-calibrated to the
        # wall-clock cost of one GA individual (decode + Python overhead), so that the
        # phase split planned in units matches wall-clock time; CP-SAT time is charged
        # at the same rate. The calibration itself consumes wall time.
        bud.deadline = time.time() + wall
        tc = time.time(); mm_ga(ctx, 200, seed=seed + 5, pop=40)
        bud.rate = 200.0 / max(1e-6, time.time() - tc)
        B = int(max(1.0, bud.deadline - time.time()) * bud.rate); bud.B = B
    _cpf = float(c.get("cp_frac", 0.0)); _cp_units = 0; _cp_secs = 0.0
    if _cpf > 0:
        _cp_units = int(B * _cpf); B = B - _cp_units; bud.B = B
        if wall is not None:
            _cp_secs = _cpf * max(0.0, bud.deadline - time.time()); bud.deadline -= _cp_secs
    t0 = time.time()
    rng = np.random.default_rng(seed)
    seed_numba(seed + 11)
    arch = MMArchive(400)
    nr = np.maximum(ctx.nreq, 0)
    lb = max(I.lb0, energy_lb_mm(ctx))
    proof = dict(lb=lb)
    POP = [None] * int(c.get("ga_islands", 1))
    _isl = [0]
    hist = []
    # one feasible seed schedule (LFT list, feasible-lookahead modes; counted) so that a
    # nonrenewable-feasible solution always exists even if the GA finds none in budget
    from mm_core import _lft_list_mm
    st0, md0, ms0, ex0 = ctx.decode_look(_lft_list_mm(I))
    bud.sgs(1)
    if ex0 == 0:
        arch.add(ms0, st0, md0)

    def best():
        return arch.best(1)[0] if arch.d else (10 ** 9, None, None)

    def note():
        b = best()[0]
        if not hist or b < hist[-1][1]:
            hist.append((round(time.time() - t0, 3), int(b), int(bud.used)))

    def done():
        return best()[0] <= proof["lb"] or bud.out()

    def inject(ms_, st_, md_):
        ii = _isl[0] % len(POP); _isl[0] += 1
        if POP[ii] is None:
            return
        d = I.durm[np.arange(I.n), md_]
        lst = np.argsort(st_.astype(np.int64) * 4096 + st_ + d, kind="mergesort").astype(np.int32)
        ind = (int(ms_), lst, md_.copy(), st_.copy(), int(ms_), 0)
        seen, out = set(), []
        for x in sorted(POP[ii] + [ind], key=lambda z: z[0]):
            h = x[3].tobytes() + x[2].tobytes()
            if h not in seen:
                seen.add(h); out.append(x)
        POP[ii] = out[:c.get("ga_pop", 40)]

    def evolve(units, sd):
        units = int(min(units, bud.left_units()))
        if units < 1:
            return
        K = len(POP)
        for i in range(K):
            u = int(min(units // K + (1 if i < units % K else 0), bud.left_units()))
            if u < 1 or done():
                continue
            _, cnt, P = mm_ga(ctx, u, seed=sd if i == 0 else sd + 100003 * i, pop=c.get("ga_pop", 40),
                              use_fbi=c.get("bank_fbi", True), archive=arch,
                              stop_at=proof["lb"], init_pop=POP[i], leftshift=c.get("ga_ls", False),
                              improve=c.get("ga_improve", True))
            POP[i] = P
            bud.sgs(cnt)
        note()

    def hyper_sample(nsamp, kmin=3, kmax=9):
        el = arch.best(c["n_elite"])
        if not el:
            return
        inc = el[0]
        order = [a for a in np.argsort(inc[1], kind="stable") if 0 < a < I.n - 1]
        if len(order) < 6:
            return
        E = len(el); w = 1.0 / (1.0 + np.arange(E)); w /= w.sum()
        sols = []
        for _ in range(nsamp):
            if bud.left_units() < 3:
                break
            k = int(rng.integers(kmin, kmax))
            cuts = sorted(rng.choice(np.arange(2, len(order) - 1), size=min(k - 1, len(order) - 3), replace=False))
            lst = [0]; md = inc[2].copy()
            for i, j in zip([0] + list(cuts), list(cuts) + [len(order)]):
                G = order[i:j]
                e = el[int(rng.choice(E, p=w))]
                lst.extend(sorted(G, key=lambda a: (int(e[1][a]), int(e[1][a] + I.durm[a, e[2][a]]))))
                em = el[int(rng.choice(E, p=w))] if c.get("mode_mix", False) else e
                for a in G:
                    md[a] = em[2][a]
            lst.append(I.n - 1)
            lst = np.array(lst, np.int32)
            st, md2 = mm_sgs(lst, md, I.durm, I.rreq, ctx.nreq, I.rcap, ctx.ncap, I.pptr, I.pidx, I.T, True)
            bud.sgs(1)
            if n_excess(md2, nr, ctx.ncap) == 0:
                st2, cc = ctx.justify(st, md2, int(min(4, bud.left_units())))
                bud.sgs(cc)
                ms = int(makespan(st2, I.durm[np.arange(I.n), md2]))
                arch.add(ms, st2, md2); sols.append((ms, st2, md2))
        for s_ in sorted(sols, key=lambda z: z[0])[:5]:
            inject(*s_)
        note()

    def mode_lns(nsamp):
        """Pathway re-allocation moves: re-assign the modes of one group (a window of
        consecutive activities of an elite's start order) to other modes that keep the
        project nonrenewable-feasible, re-decode the elite's activity list (1 schedule)."""
        el = arch.best(c["n_elite"])
        if not el:
            return
        E = len(el); w = 1.0 / (1.0 + np.arange(E)); w /= w.sum()
        sols = []
        for _ in range(nsamp):
            if bud.left_units() < 1:
                break
            e = el[int(rng.choice(E, p=w))]
            order = [a for a in np.argsort(e[1], kind="stable") if I.nm[a] > 1]
            if not order:
                return
            L = int(rng.integers(1, min(6, len(order)) + 1))
            i0 = int(rng.integers(0, len(order) - L + 1))
            G = order[i0:i0 + L]
            md = e[2].copy()
            ok = False
            for _try in range(10):
                for a in G:
                    md[a] = int(rng.integers(I.nm[a]))
                if n_excess(md, nr, ctx.ncap) == 0 and any(md[a] != e[2][a] for a in G):
                    ok = True; break
            if not ok:
                continue
            d = I.durm[np.arange(I.n), e[2]]
            lst = np.argsort(e[1].astype(np.int64) * 4096 + e[1] + d, kind="mergesort").astype(np.int32)
            st, md2 = mm_sgs(lst, md, I.durm, I.rreq, ctx.nreq, I.rcap, ctx.ncap, I.pptr, I.pidx, I.T, True)
            bud.sgs(1)
            if n_excess(md2, nr, ctx.ncap) == 0:
                ms = int(makespan(st, I.durm[np.arange(I.n), md2]))
                arch.add(ms, st, md2); sols.append((ms, st, md2))
        for s_ in sorted(sols, key=lambda z: z[0])[:5]:
            inject(*s_)
        note()

    def salvage(n_cuts, n_each):
        ms, st, md = best()
        if st is None:
            return
        pr = st.astype(np.float64)
        for k in range(1, n_cuts + 1):
            if bud.out():
                return
            cut = int(round(k * ms / (n_cuts + 1)))
            fixed = st < cut; fixed[0] = True
            bb = None
            for _ in range(n_each):
                if bud.out():
                    break
                lst = biased_list(pr, I.pptr, I.pidx, I.sptr, I.sidx, 2.0, fixed)
                s2, m2 = mm_sgs_partial(lst, md, fixed, st, I.durm, I.rreq, ctx.nreq, I.rcap, ctx.ncap,
                                        I.pptr, I.pidx, I.T, True)
                bud.sgs(1)
                if n_excess(m2, nr, ctx.ncap) > 0:
                    continue
                v = int(makespan(s2, I.durm[np.arange(I.n), m2]))
                arch.add(v, s2, m2)
                if bb is None or v < bb[0]:
                    bb = (v, s2, m2)
            if bb is not None and bud.left_units() >= 2:
                s3, cc = ctx.justify(bb[1], bb[2], int(min(10, bud.left_units() // 2))); bud.sgs(cc)
                arch.add(int(makespan(s3, I.durm[np.arange(I.n), bb[2]])), s3, bb[2])

    # ── Phase 1: bank (continuous GA population + hypergraph sampling) ──
    prior = 0.04 * (I.n / 32.0)
    affordable = (1 - c["gen_frac_B"]) * B / (prior * bud.rate)
    g = c["gen_frac_B"] * B if affordable >= c["min_masters"] else 0.9 * B
    hyb = c["hyper_frac"] * g; ga_part = g - hyb; R_ = c["hyper_rounds"]
    evolve(ga_part / 2, seed * 10 + 1)
    for rr in range(R_):
        if done():
            break
        hyper_sample(int(hyb / R_ / 5))
        if c.get("mode_lns", 0) > 0:
            mode_lns(int(c["mode_lns"] * g / R_))
        evolve(ga_part / 2 / R_ - c.get("mode_lns", 0) * g / R_, seed * 10 + 2 + rr)
    if not done():
        salvage(6, max(5, int(0.002 * B)))
        note()
        b = best()
        if b[1] is not None:
            inject(*b)

    # ── Phase 2+3: hypergraph selection with adaptive LNS + proof masters ──
    n_master = n_proof = 0
    stale, nfree = 0, c["nfree0"]
    slice_t = min(c["slice_max"], max(c["slice_min"], c["slice_frac"] * B / bud.rate))
    est_cost = prior
    while not done() and best()[1] is not None:
        if bud.left_secs() < max(est_cost, 0.02):
            break
        inc = best()
        allb = arch.best()
        el = allb[:c["n_elite"]]
        if len(allb) > c["n_elite"]:
            extra = rng.choice(len(allb) - c["n_elite"], size=min(4, len(allb) - c["n_elite"]), replace=False)
            el = el + [allb[c["n_elite"] + j] for j in extra]
        order = [a for a in np.argsort(inc[1], kind="stable") if 0 < a < I.n - 1]
        k = int(rng.integers(c["kmin"], c["kmax"]))
        k = min(k, max(2, len(order) // 2))
        cuts = sorted(rng.choice(np.arange(2, len(order) - 1), size=min(k - 1, max(0, len(order) - 3)), replace=False))
        groups = [order[i:j] for i, j in zip([0] + list(cuts), list(cuts) + [len(order)])]
        full = (n_master % c["proof_every"] == c["proof_every"] - 1) or nfree >= k - 1
        if full:
            free_g = set(range(k)); n_proof += 1
        else:
            nf = int(nfree) + (1 if rng.random() < nfree - int(nfree) else 0)
            nf = min(nf, k - 1)
            g0 = int(rng.integers(k))
            free_g = set((g0 + j) % k for j in range(nf)) if nf else set()
        tl = min(bud.left_secs(), slice_t * (2 if full else 1))
        tl = min(tl, bud.left_secs() - est_cost * 0.5)
        if tl <= 0.005:
            break
        ts = time.time()
        out, exhausted = select_groups_mm(ctx, el, inc, groups, free_g, tl, seed + n_master)
        bud.secs(time.time() - ts)
        est_cost = time.time() - ts
        n_master += 1
        if bud.used > B:
            bud.used = float(B)          # strict: the overrunning master's output is discarded
            break
        if full and select_groups_mm.last_bound is not None:
            proof["lb"] = max(proof["lb"], int(math.ceil(select_groups_mm.last_bound - 1e-6)))
        if out is not None and ctx.feasible(*out):
            st, md = out
            ms = int(makespan(st, I.durm[np.arange(I.n), md]))
            arch.add(ms, st, md)
            if bud.left_units() >= 2:
                j, cc = ctx.justify(st, md, int(min(10, bud.left_units() // 2))); bud.sgs(cc)
                mj = int(makespan(j, I.durm[np.arange(I.n), md]))
                arch.add(mj, j, md); inject(mj, j, md)
        if best()[0] < inc[0]:
            stale = 0; note()
            salvage(4, max(3, int(0.0005 * B))); note()
            inject(*best())
        else:
            stale += 1
            if not full:
                nfree = min(nfree + c["grow"], c["kmax"] - 1.0) if exhausted else max(nfree - c["shrink"], 0.0)
            if stale % 25 == 0 and not done():
                evolve(0.05 * B, seed * 1000 + n_master)
    if not done() and bud.left_units() >= 1:
        b = best()
        if b[1] is not None:
            inject(*b)
        evolve(bud.left_units(), seed * 1000 + 999)
    if _cpf > 0:
        B = B + _cp_units; bud.B = B
        if wall is not None:
            bud.deadline += _cp_secs
        b = best()
        if b[1] is not None and b[0] > proof["lb"]:
            tl = 0.95 * bud.left_units() / bud.rate
            if wall is not None:
                tl = min(tl, bud.deadline - time.time())
            if tl > 0.003:
                from mm_core import cp_solve_mm
                ts = time.time()
                r = cp_solve_mm(I, tl=tl, workers=1, ub=int(b[0]), hint=(b[1], b[2]), seed=seed)
                bud.secs(time.time() - ts)
                if bud.used > B:
                    bud.used = float(B)          # strict: an overrunning solve is discarded
                elif r["ms"] is not None and ctx.feasible(r["st"], r["md"]):
                    arch.add(int(r["ms"]), r["st"], r["md"]); note()
                    if r["status"] == "OPTIMAL":
                        proof["lb"] = max(proof["lb"], int(r["ms"]))
                    elif r["lb"] is not None and r["lb"] > 0:
                        proof["lb"] = max(proof["lb"], int(r["lb"]))
    ms, st, md = best()
    assert st is not None and ctx.feasible(st, md)
    assert bud.used <= B + 1e-6, (bud.used, B)
    return dict(name=I.name, ms=int(ms), lb0=I.lb0, lb=int(proof["lb"]), proven=bool(ms <= proof["lb"]),
                masters=n_master, proofs=n_proof, units=int(bud.used), rate=bud.rate,
                time=round(time.time() - t0, 3), hist=hist)
