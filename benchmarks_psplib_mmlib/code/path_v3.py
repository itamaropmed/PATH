"""PATH v3 for RCPSP (v2 + schedule-count budget accounting + lower bounds/proofs)

Original v2 notes:
PATH v2 for RCPSP — time-budgeted, single-thread.

Phase 1  bank: Hartmann SAGA with Lamarckian FBI (2 diverse seeds) +
         suffix salvage around the incumbent.
Phase 2  hypergraph: the activities are partitioned into k shared groups
         (contiguous windows of the incumbent's activity order). Every elite
         schedule e contributes, for every group g, a *path* = the relative
         timing of g's activities in e (a floating template). Because all elites
         share the same partition, ANY choice of one template per group covers
         every activity exactly once — full combinatorial recombination.
         Optionally one group is 'free' (no template) — a large-neighbourhood
         relaxation of the hypergraph.
Phase 3  selection: CP-SAT chooses one template per group and a start offset
         sigma_g per group; conflicts (precedence, cumulative capacity) are the
         hyperedges. Incumbent hinted → monotone. New solutions are justified
         (FBI), added to the bank, and salvaged; repeat until the deadline.
"""
from __future__ import annotations
import time
import numpy as np
from ortools.sat.python import cp_model
from core import (serial_sgs_partial, makespan, fbi, biased_list, seed_numba,
                  list_from_schedule, check_feasible)
from saga import saga, Archive


def _justify(inst, st):
    s2, _ = fbi(st, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx,
                inst.sptr, inst.sidx, inst.T, 10)
    return s2 if makespan(s2, inst.dur) <= makespan(st, inst.dur) else st


def salvage(inst, arch, ms, st, n_cuts, n_each, deadline):
    pr = st.astype(np.float64)
    for k in range(1, n_cuts + 1):
        if time.time() >= deadline:
            return
        cut = int(round(k * ms / (n_cuts + 1)))
        fixed = st < cut
        fixed[0] = True
        best = None
        for _ in range(n_each):
            lst = biased_list(pr, inst.pptr, inst.pidx, inst.sptr, inst.sidx, 2.0, fixed)
            s2 = serial_sgs_partial(lst, fixed, st, inst.dur, inst.req, inst.cap,
                                    inst.pptr, inst.pidx, inst.T)
            m2 = int(makespan(s2, inst.dur))
            arch.add(m2, s2)
            if best is None or m2 < best[0]:
                best = (m2, s2)
        s3 = _justify(inst, best[1])
        arch.add(int(makespan(s3, inst.dur)), s3)


def _conflict_pairs(inst):
    if not hasattr(inst, "_cp"):
        q = inst.req.astype(np.int64)
        cp = ((q[:, None, :] + q[None, :, :]) > inst.cap[None, None, :]).any(axis=2)
        cp[0, :] = cp[:, 0] = cp[-1, :] = cp[:, -1] = False
        np.fill_diagonal(cp, False)
        inst._cp = cp
    return inst._cp


def select_groups(inst, elites, inc, groups, free_g, tl, seed, strict=False, mode="offset"):
    """CP-SAT over the shared-partition hypergraph."""
    n = inst.n
    real = range(1, n - 1)
    inc_ms = int(makespan(inc, inst.dur))
    m = cp_model.CpModel()
    S = [None] * n
    for a in real:
        S[a] = m.NewIntVar(int(inst.es[a]), inc_ms - int(inst.dur[a]), "")
    C = m.NewIntVar(inst.lb0, inc_ms - 1 if strict else inc_ms, "C")
    for gi, G in enumerate(groups):
        if gi in free_g:
            continue
        if mode == "order":
            cpm = _conflict_pairs(inst)
            temps = {}
            inc_key = None
            for ms, st in [(None, inc)] + list(elites):
                pairs = tuple(sorted((a, b) for a in G for b in G
                                     if cpm[a, b] and st[a] + inst.dur[a] <= st[b]))
                temps.setdefault(pairs, None)
                if inc_key is None:
                    inc_key = pairs
            xs = []
            for key in temps:
                x = m.NewBoolVar("")
                xs.append(x)
                m.AddHint(x, key == inc_key)
                for a, b in key:
                    m.Add(S[b] >= S[a] + int(inst.dur[a])).OnlyEnforceIf(x)
            m.AddExactlyOne(xs)
            continue
        # distinct templates for this group
        # distinct templates for this group
        temps = {}
        for ms, st in elites:
            base = min(int(st[a]) for a in G)
            key = tuple(int(st[a]) - base for a in G)
            temps.setdefault(key, base)
        inc_base = min(int(inc[a]) for a in G)
        inc_key = tuple(int(inc[a]) - inc_base for a in G)
        temps.setdefault(inc_key, inc_base)
        lo = min(int(inst.es[a]) for a in G)
        sig = m.NewIntVar(0, inc_ms, "")
        keys = list(temps)
        ci = keys.index(inc_key)
        c = m.NewIntVar(0, len(keys) - 1, "")
        m.AddHint(c, ci)
        for j, a in enumerate(G):
            vals = [kk[j] for kk in keys]
            if min(vals) == max(vals):
                m.Add(S[a] == sig + vals[0])
            else:
                ra = m.NewIntVar(min(vals), max(vals), "")
                m.AddElement(c, vals, ra)
                m.Add(S[a] == sig + ra)
        m.AddHint(sig, inc_base)
    for a in real:
        for b in inst.succ[a]:
            if b == n - 1:
                m.Add(C >= S[a] + int(inst.dur[a]))
            else:
                m.Add(S[b] >= S[a] + int(inst.dur[a]))
    iv = {a: m.NewFixedSizeIntervalVar(S[a], int(inst.dur[a]), "") for a in real if inst.dur[a] > 0}
    for r in range(inst.R):
        A = [a for a in iv if inst.req[a, r] > 0]
        m.AddCumulative([iv[a] for a in A], [int(inst.req[a, r]) for a in A], int(inst.cap[r]))
    for a in real:
        m.AddHint(S[a], int(inc[a]))
    m.AddHint(C, inc_ms)
    m.Minimize(C)
    sol = cp_model.CpSolver()
    sol.parameters.max_time_in_seconds = max(0.05, tl)
    sol.parameters.num_workers = 1
    sol.parameters.random_seed = seed
    st = sol.Solve(m)
    select_groups.last_bound = sol.BestObjectiveBound() if st != cp_model.INFEASIBLE else None
    if st == cp_model.INFEASIBLE:
        return None, True          # neighbourhood exhausted (proved no improvement)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, False
    out = np.zeros(n, np.int32)
    for a in real:
        out[a] = sol.Value(S[a])
    out[n - 1] = max(out[a] + inst.dur[a] for a in inst.pred[n - 1])
    exhausted = st == cp_model.OPTIMAL and int(sol.ObjectiveValue()) >= inc_ms
    select_groups.last_bound = sol.BestObjectiveBound()
    return out, exhausted



# ════════════════════════ v3: budget + bounds ════════════════════════
import math
from core import serial_sgs


class Budget:
    """Either wall-clock seconds (T) or Hartmann–Kolisch schedule count (B).
    In schedule mode every SGS pass counts 1 (FBI passes included, partial
    schedules count 1), and any non-SGS work (CP-SAT model build + solve) is
    charged as elapsed_seconds × the instance's measured pure-SGS rate."""
    def __init__(self, T=None, B=None):
        self.T, self.B = T, B
        self.t0 = time.time()
        self.used = 0.0
        self.rate = None
        self.deadline = None          # optional wall-clock cap (equal-time protocol)

    def sgs(self, n):
        self.used += n

    def secs(self, dt):
        if self.B is not None:
            self.used += dt * self.rate

    def left_units(self):
        u = self.B - self.used
        if self.deadline is not None:
            u = min(u, (self.deadline - time.time()) * self.rate)
        return u

    def left_secs(self):
        if self.B is not None:
            return max(0.0, self.left_units() / self.rate)
        return self.t0 + self.T - time.time()

    def out(self):
        return self.left_secs() <= 0 if self.B is None else self.left_units() <= 0


def energy_lb(inst):
    real = range(1, inst.n - 1)
    lb = 0
    for r in range(inst.R):
        e = sum(int(inst.dur[a]) * int(inst.req[a, r]) for a in real)
        lb = max(lb, math.ceil(e / int(inst.cap[r])))
    return lb


def _justify_c(inst, st, max_units=10 ** 9):
    it = int(min(10, max_units // 2))
    if it < 1:
        return st, 0
    s2, c = fbi(st, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx,
                inst.sptr, inst.sidx, inst.T, it)
    return (s2 if makespan(s2, inst.dur) <= makespan(st, inst.dur) else st), int(c)


def salvage_b(inst, arch, ms, st, n_cuts, n_each, bud):
    pr = st.astype(np.float64)
    for k in range(1, n_cuts + 1):
        if bud.out():
            return
        cut = int(round(k * ms / (n_cuts + 1)))
        fixed = st < cut
        fixed[0] = True
        best = None
        for _ in range(n_each):
            if bud.out():
                break
            lst = biased_list(pr, inst.pptr, inst.pidx, inst.sptr, inst.sidx, 2.0, fixed)
            s2 = serial_sgs_partial(lst, fixed, st, inst.dur, inst.req, inst.cap,
                                    inst.pptr, inst.pidx, inst.T)
            bud.sgs(1)
            m2 = int(makespan(s2, inst.dur))
            arch.add(m2, s2)
            if best is None or m2 < best[0]:
                best = (m2, s2)
        if best is not None and not bud.out():
            s3, c = _justify_c(inst, best[1], bud.left_units() if bud.B is not None else 10 ** 9); bud.sgs(c)
            arch.add(int(makespan(s3, inst.dur)), s3)


def measure_rate(inst, n=300, reps=5):
    """Pure serial-SGS throughput on this instance (max over repeats = the most
    conservative conversion, i.e. CP-SAT seconds are charged as many schedules
    as possible)."""
    excl = np.zeros(inst.n, np.bool_)
    lists = [biased_list(inst.lf.astype(np.float64), inst.pptr, inst.pidx, inst.sptr,
                         inst.sidx, 1.0, excl) for _ in range(n)]
    best = 0.0
    for _ in range(reps):
        t = time.perf_counter()
        for l in lists:
            serial_sgs(l, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
        best = max(best, n / max(1e-6, time.perf_counter() - t))
    return best



def hyper_sample(inst, arch, inc, elites, n, bud, rng, kmin=3, kmax=9):
    """Cheap exploration of the shared-partition hypergraph: groups = contiguous
    windows of the incumbent's start order; for each group pick one elite's
    internal order (rank-biased); concatenate → precedence-feasible activity list
    → serial or parallel SGS → justified. Each candidate costs SGS passes (counted)."""
    order = [a for a in np.argsort(inc, kind="stable") if 0 < a < inst.n - 1]
    E = len(elites)
    w = 1.0 / (1.0 + np.arange(E)); w /= w.sum()
    out = []
    for _ in range(n):
        if bud.out() or bud.left_units() < 3:
            break
        k = int(rng.integers(kmin, kmax))
        cuts = sorted(rng.choice(np.arange(2, len(order) - 1), size=min(k - 1, max(0, len(order) - 3)), replace=False))
        lst = [0]
        for i, j in zip([0] + list(cuts), list(cuts) + [len(order)]):
            G = order[i:j]
            e = elites[int(rng.choice(E, p=w))][1]
            lst.extend(sorted(G, key=lambda a: (int(e[a]), int(e[a] + inst.dur[a]))))
        lst.append(inst.n - 1)
        lst = np.array(lst, np.int32)
        if rng.random() < 0.5:
            st = serial_sgs(lst, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
        else:
            from core import parallel_sgs
            st = parallel_sgs(lst, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T)
        bud.sgs(1)
        st2, c = _justify_c(inst, st, min(4, bud.left_units()) if bud.B is not None else 4)
        bud.sgs(c)
        arch.add(int(makespan(st2, inst.dur)), st2)
        out.append(st2)
    return out

# FROZEN configuration v4 (chosen on the J30 tuning set + a J90 validation sample only;
# J30-test, J60, J120 never used for any design or parameter decision)
FROZEN = dict(continuous="auto", min_masters=1, hyper_frac=0.2, hyper_rounds=4, mode="order", gen_frac=0.15, gen_frac_B=0.5, gen_cap_s=1.5, n_elite=10, nfree0=0.0,
              grow=0.5, shrink=0.25, slice_frac=0.03, slice_max=0.25, slice_min=0.06,
              kmin=4, kmax=9, proof_every=8)


def run(inst, T=None, B=None, seed=0, cfg=FROZEN):
    c = cfg
    bud = Budget(T=T, B=B)
    _POP = max(int(cfg.get("ga_pop", 40)), int(round(float(cfg.get("ga_pop_per_act", 0)) * inst.n)))
    _saf = float(cfg.get("sa_frac", 0.0)); _sa_units = 0; _sa_secs = 0.0
    if inst.n > int(cfg.get("sa_n_max", 10 ** 9)):      # annealing tail only for small projects
        _saf = 0.0
    if _saf > 0 and B is not None:
        _sa_units = int(B * _saf); B = B - _sa_units; bud.B = B
    elif _saf > 0 and T is not None:
        _sa_secs = T * _saf; T = T - _sa_secs; bud.T = T
    if B is not None:
        bud.rate = measure_rate(inst)          # not charged: calibration only
    t0 = time.time()
    rng = np.random.default_rng(seed)
    seed_numba(seed + 11)
    arch = Archive(cap=400)
    hist = []
    lb = max(inst.lb0, energy_lb(inst))
    proof = dict(lb=lb, proven=False)

    def best():
        return arch.best(1)[0]

    def note():
        b = best()[0]
        if not hist or b < hist[-1][1]:
            hist.append((round(time.time() - t0, 3), int(b), int(bud.used)))

    def done():
        return best()[0] <= proof["lb"] or bud.out()

    # ── Phase 1: bank (two diverse SAGA+FBI runs) ──
    POP = [None]                         # the single evolving GA population (v4)

    def inject(st_):
        """Feed a schedule found elsewhere (hypergraph / salvage) into the GA population."""
        if POP[0] is None:
            return
        ms_ = int(makespan(st_, inst.dur))
        ind = (ms_, list_from_schedule(st_, inst.dur), 0, st_)
        P_ = sorted(POP[0] + [ind], key=lambda x: x[0])
        seen, out_ = set(), []
        for x in P_:
            h = x[3].tobytes()
            if h not in seen:
                seen.add(h); out_.append(x)
        POP[0] = out_[:_POP]

    def evolve(units, sd):
        """Continue the GA population for `units` schedules (strict)."""
        units = int(min(units, bud.left_units()))
        if units < 1:
            return
        _, _, cnt, P_ = saga(inst, units, seed=sd, pop=_POP, use_fbi=True, archive=arch,
                             stop_at=proof["lb"], init_pop=POP[0])
        POP[0] = P_
        bud.sgs(cnt); note()

    if B is not None and c["continuous"] == "auto":
        # if not even one hypergraph solve fits the budget, do not fragment the GA:
        # one continuous population; otherwise keep the diverse two-run bank (v3).
        prior = 0.04 * (inst.n / 32.0)
        affordable = (1 - c["gen_frac_B"]) * B / (prior * bud.rate)
        c = dict(c, continuous=affordable < c["min_masters"])
    if B is not None and c["continuous"]:
        prior = 0.04 * (inst.n / 32.0)
        affordable = (1 - c["gen_frac_B"]) * B / (prior * bud.rate)
        g = c["gen_frac_B"] * B if affordable >= c["min_masters"] else 0.9 * B
        if c["hyper_frac"] > 0:
            # interleave GA evolution with SGS-decoded hypergraph sampling
            hyb = c["hyper_frac"] * g; ga_part = g - hyb; R_ = c["hyper_rounds"]
            evolve(ga_part / 2, seed * 10 + 1)
            for rr in range(R_):
                if done():
                    break
                el_ = arch.best(c["n_elite"])
                inc_ = el_[0][1]
                sols = hyper_sample(inst, arch, inc_, el_, int(hyb / R_ / 5), bud, rng)
                for st_ in sorted(sols, key=lambda z: makespan(z, inst.dur))[:5]:
                    inject(st_)
                note()
                evolve(ga_part / 2 / R_, seed * 10 + 2 + rr)
        else:
            evolve(g, seed * 10 + 1)
    elif B is not None:
        g = c["gen_frac_B"] * B
        for s_ in (1, 2):
            share = g / 2 if s_ == 1 else g - bud.used
            if share <= 0:
                break
            _, _, cnt, _ = saga(inst, int(max(1, share)), seed=seed * 10 + s_, pop=_POP,
                                use_fbi=True, archive=arch, stop_at=lb)
            bud.sgs(cnt); note()
            if best()[0] <= lb:
                break
    else:
        gt = min(c["gen_frac"] * T, c["gen_cap_s"])
        _, _, cnt, _ = saga(inst, 10 ** 9, seed=seed * 10 + 1, pop=_POP, use_fbi=True,
                            archive=arch, stop_at=lb, deadline=t0 + gt / 2)
        note()
        if best()[0] > lb:
            saga(inst, 10 ** 9, seed=seed * 10 + 2, pop=_POP, use_fbi=True, archive=arch,
                 stop_at=lb, deadline=t0 + gt)
            note()
    if not done():
        ms, st = best()
        salvage_b(inst, arch, ms, st, 6, 60 if B is None else max(5, int(0.002 * B)), bud)
        note(); inject(best()[1])

    # ── Phase 2+3: shared-partition hypergraph + adaptive LNS + proofs ──
    n_master = n_proof = 0
    stale = 0
    nfree = c["nfree0"]
    horizon_s = T if T is not None else B / bud.rate
    slice_t = min(c["slice_max"], max(c["slice_min"], c["slice_frac"] * horizon_s))
    est_cost = 0.04 * (inst.n / 32.0) if B is not None else None   # prior: build+solve secs
    while not done():
        if B is not None and est_cost is not None and bud.left_secs() < max(est_cost, 0.02):
            break            # a master no longer fits the schedule budget
        inc_ms, inc = best()
        allb = arch.best()
        el = allb[:c["n_elite"]]
        if len(allb) > c["n_elite"]:
            extra = rng.choice(len(allb) - c["n_elite"], size=min(4, len(allb) - c["n_elite"]),
                               replace=False)
            el = el + [allb[c["n_elite"] + j] for j in extra]
        order = [a for a in np.argsort(inc, kind="stable") if 0 < a < inst.n - 1]
        k = int(rng.integers(c["kmin"], c["kmax"]))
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
        if B is not None:
            tl = min(tl, bud.left_secs() - (est_cost or 0.0) * 0.5)
        if tl <= 0.005:
            break
        ts = time.time()
        out, exhausted = select_groups(inst, el, inc, groups, free_g, tl,
                                       seed + n_master, strict=False, mode=c["mode"])
        bud.secs(time.time() - ts)
        est_cost = time.time() - ts
        n_master += 1
        if B is not None and bud.used > B:
            bud.used = float(B)   # strict: the overrunning master's output is discarded,
            break                 # and nothing after the budget is counted
        if full and select_groups.last_bound is not None:
            proof["lb"] = max(proof["lb"], int(math.ceil(select_groups.last_bound - 1e-6)))
        if out is not None and check_feasible(inst, out):
            arch.add(int(makespan(out, inst.dur)), out)
            j, cc = _justify_c(inst, out, bud.left_units() if B is not None else 10 ** 9); bud.sgs(cc)
            arch.add(int(makespan(j, inst.dur)), j)
            inject(j)
        if best()[0] < inc_ms:
            stale = 0
            note()
            ms, st = best()
            salvage_b(inst, arch, ms, st, 4, 20 if B is None else max(3, int(0.0005 * B)), bud)
            note(); inject(best()[1])
        else:
            stale += 1
            if not full:
                nfree = min(nfree + c["grow"], c["kmax"] - 1.0) if exhausted else max(nfree - c["shrink"], 0.0)
            if stale % 25 == 0 and not done():
                lists = [list_from_schedule(s_, inst.dur) for _, s_ in arch.best(40)]
                if B is not None and c["continuous"] and POP[0] is not None:
                    evolve(0.05 * B, seed * 1000 + n_master)
                elif B is not None:
                    _, _, cnt, _ = saga(inst, int(max(1, min(bud.left_units(), 0.05 * B))),
                                        seed=seed * 1000 + n_master, pop=_POP, use_fbi=True,
                                        init_lists=lists, archive=arch, stop_at=proof["lb"])
                    bud.sgs(cnt)
                else:
                    saga(inst, 10 ** 9, seed=seed * 1000 + n_master, pop=_POP, use_fbi=True,
                         init_lists=lists, archive=arch, stop_at=proof["lb"],
                         deadline=min(t0 + T, time.time() + 0.05 * T))
                note()
    # spend any remaining schedule budget on bank generation (EM step)
    if B is not None and c["continuous"] and POP[0] is not None and not done() and bud.left_units() >= 1:
        ms_, st_ = best(); inject(st_)
        evolve(bud.left_units(), seed * 1000 + 999)
    elif B is not None and not done() and bud.left_units() >= 50:
        lists = [list_from_schedule(s_, inst.dur) for _, s_ in arch.best(40)]
        _, _, cnt, _ = saga(inst, int(bud.left_units()), seed=seed * 1000 + 999, pop=_POP,
                            use_fbi=True, init_lists=lists, archive=arch, stop_at=proof["lb"])
        bud.sgs(cnt); note()
    if _saf > 0 and best()[0] > proof["lb"]:
        from baselines import sa_bl
        if B is not None:
            B = B + _sa_units; bud.B = B
            units = int(bud.left_units())
        else:
            units = int(_sa_secs * bud.rate) if bud.rate else int(_sa_secs * measure_rate(inst))
        if units >= 10:
            _, inc = best()
            tr_sa = []
            st_sa, ms_sa, cnt_sa = sa_bl(inst, units, seed=seed * 7919 + 17, stop_at=proof["lb"],
                                         lst0=list_from_schedule(inc, inst.dur), trace=tr_sa)
            for c_, m_ in tr_sa:
                if not hist or m_ < hist[-1][1]:
                    hist.append((round(time.time() - t0, 3), int(m_), int(bud.used + c_)))
            bud.sgs(cnt_sa); arch.add(int(ms_sa), st_sa); note()
    elif _saf > 0 and B is not None:
        B = B + _sa_units; bud.B = B
    ms, st = best()
    assert check_feasible(inst, st)
    if B is not None:
        assert bud.used <= B + 1e-6, (bud.used, B)
    proof["proven"] = bool(ms <= proof["lb"])
    return dict(name=inst.name, ms=int(ms), lb0=inst.lb0, lb=int(proof["lb"]),
                proven=proof["proven"], masters=n_master, proofs=n_proof,
                units=int(bud.used), rate=bud.rate, time=round(time.time() - t0, 3),
                t_best=hist[-1][0] if hist else 0.0, hist=hist)
