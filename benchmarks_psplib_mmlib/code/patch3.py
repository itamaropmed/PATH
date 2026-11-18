"""Patch 3 (idempotent): paper-faithful Hartmann options + convergence traces for SA / GNN.
Defaults keep the previous behaviour exactly."""
import os
G = []


def patch(fn, old, new, guard):
    s = open(fn).read()
    if guard in s:
        return
    assert s.count(old) == 1, (fn, old[:70])
    open(fn, "w").write(s.replace(old, new)); G.append(fn)


# ---- SAGA: init rule (Hartmann 2002: regret-based biased sampling, LFT or LST with prob 0.5) + clone handling
patch("saga.py", "         init_pop=None, trace=None):", "         init_pop=None, trace=None, init=\"lft\", dedup=True):", 'init="lft", dedup=True')
patch("saga.py",
      "            lst = biased_list(prio, inst.pptr, inst.pidx, inst.sptr, inst.sidx, 1.0, excl)\n        P.append(evaluate(lst, int(rng.integers(2))))",
      "            pr_ = prio if (init == \"lft\" or rng.random() < 0.5) else inst.ls.astype(np.float64)\n"
      "            lst = biased_list(pr_, inst.pptr, inst.pidx, inst.sptr, inst.sidx, 1.0, excl)\n        P.append(evaluate(lst, int(rng.integers(2))))",
      "pr_ = prio if (init")
patch("saga.py",
      "        seen = set(); merged = []\n",
      "        if not dedup:                    # Hartmann 2002: no anti-clone mechanism\n"
      "            P = sorted(P + kids, key=lambda x: x[0])[:pop]\n"
      "            if P[0][0] < best[0]:\n                best = P[0]; saga.t_improve = _t.time()\n"
      "            continue\n"
      "        seen = set(); merged = []\n", "if not dedup:                    # Hartmann 2002")

# ---- Hartmann MM-GA: paper restart scheme (new island of POP x GEN individuals until the budget is used)
patch("hartmann_mm.py", "deadline=None, trace=None):\n", "deadline=None, trace=None, restart=None):\n", "trace=None, restart=None")
patch("hartmann_mm.py",
      "    share = [budget // islands + (1 if i < budget % islands else 0) for i in range(islands)]\n",
      "    if restart:                          # Hartmann (1997/2001): islands of `restart` individuals each\n"
      "        islands = max(1, -(-int(budget) // int(restart)))\n"
      "        share = [min(int(restart), int(budget) - i * int(restart)) for i in range(islands)]\n"
      "    else:\n"
      "        share = [budget // islands + (1 if i < budget % islands else 0) for i in range(islands)]\n",
      "if restart:                          # Hartmann")

# ---- SM SA (Bouleimen & Lecocq): improvement trace from the numba kernel
s = open("baselines.py").read()
if "tr_c" not in s:
    s = s.replace("def sa_bl_kernel(lst0, dur, req, cap, pptr, pidx, sptr, sidx, T, budget, stop_at,\n                 alpha, n_calib):",
                  "def sa_bl_kernel(lst0, dur, req, cap, pptr, pidx, sptr, sidx, T, budget, stop_at,\n                 alpha, n_calib, tr_c, tr_m):")
    s = s.replace("    best_ms = cur_ms\n    best_st = st.copy()\n    # calibrate", "    best_ms = cur_ms\n    best_st = st.copy()\n    ntr = 0\n    tr_c[0] = cnt; tr_m[0] = best_ms; ntr = 1\n    # calibrate")
    s = s.replace("        if m2 < best_ms:\n            best_ms = m2; best_st = s2.copy()\n        _shift(cur, pos, j, i)",
                  "        if m2 < best_ms:\n            best_ms = m2; best_st = s2.copy()\n            if ntr < tr_c.shape[0]:\n                tr_c[ntr] = cnt; tr_m[ntr] = m2; ntr += 1\n        _shift(cur, pos, j, i)")
    s = s.replace("                if m2 < best_ms:\n                    best_ms = m2; best_st = s2.copy(); best_lst = cur.copy()",
                  "                if m2 < best_ms:\n                    best_ms = m2; best_st = s2.copy(); best_lst = cur.copy()\n"
                  "                    if ntr < tr_c.shape[0]:\n                        tr_c[ntr] = cnt; tr_m[ntr] = m2; ntr += 1")
    s = s.replace("            cur_ms = best_ms\n    return best_st, best_ms, cnt\n", "            cur_ms = best_ms\n    return best_st, best_ms, cnt, ntr\n")
    s = s.replace("def sa_bl(inst, budget, seed=0, stop_at=0, alpha=0.9):\n    seed_numba(seed + 7)\n    st, ms, cnt = sa_bl_kernel(",
                  "def sa_bl(inst, budget, seed=0, stop_at=0, alpha=0.9, trace=None):\n    seed_numba(seed + 7)\n"
                  "    tc = np.zeros(4096, np.int64); tm = np.zeros(4096, np.int64)\n    st, ms, cnt, ntr = sa_bl_kernel(")
    s = s.replace("alpha, min(50, max(1, budget // 20)))\n    return st, int(ms), int(cnt)",
                  "alpha, min(50, max(1, budget // 20)), tc, tm)\n"
                  "    if trace is not None:\n        trace.extend((int(tc[k]), int(tm[k])) for k in range(ntr))\n"
                  "    return st, int(ms), int(cnt)")
    assert "tr_c" in s and "ntr = 1" in s and s.count("tr_c[ntr] = cnt") == 2 and "tc, tm)" in s
    # GNN (single mode): trace
    old = "def gnn_run_np(net, inst, budget, seed=0, stop_at=0, rate=None, tau=1.0):"
    assert s.count(old) == 1
    s = s.replace(old, "def gnn_run_np(net, inst, budget, seed=0, stop_at=0, rate=None, tau=1.0, trace=None):")
    old = "        if ms < best_ms:\n            best_ms, best_st = ms, st\n            if ms <= stop_at:\n                break\n    return best_st, best_ms, used"
    assert s.count(old) == 1
    s = s.replace(old, "        if ms < best_ms:\n            best_ms, best_st = ms, st\n            if trace is not None:\n                trace.append((round(used), ms))\n"
                       "            if ms <= stop_at:\n                break\n    return best_st, best_ms, used")
    open("baselines.py", "w").write(s); G.append("baselines.py")

# ---- MM SA and MM GNN traces
patch("mm_core.py", "          improve=False, reheat=1e-3, deadline=None):", "          improve=False, reheat=1e-3, deadline=None, trace=None):", "reheat=1e-3, deadline=None, trace=None")
patch("mm_core.py",
      "        s, m2, ms_, ex_ = ctx.decode(l, m, improve)\n        cnt += 1\n        return ctx.fitness(ms_, ex_), s, m2, ms_\n",
      "        s, m2, ms_, ex_ = ctx.decode(l, m, improve)\n        cnt += 1\n"
      "        if trace is not None and ex_ == 0 and (not trace or ms_ < trace[-1][1]):\n            trace.append((cnt, int(ms_)))\n"
      "        return ctx.fitness(ms_, ex_), s, m2, ms_\n", "trace.append((cnt, int(ms_)))")
patch("mm_core.py", "def mm_gnn(ctx: MMCtx, net, budget, seed=0, stop_at=0, rate=None, tau=1.0, deadline=None):",
      "def mm_gnn(ctx: MMCtx, net, budget, seed=0, stop_at=0, rate=None, tau=1.0, deadline=None, trace=None):", "deadline=None, trace=None):\n    \"\"\"GNN policy")
patch("mm_core.py",
      "        if best is None or f < best[0]:\n            best = (f, st, md, ms)\n            if f <= stop_at:\n                break\n    return best, used",
      "        if best is None or f < best[0]:\n            best = (f, st, md, ms)\n"
      "            if trace is not None and ex == 0 and (not trace or ms < trace[-1][1]):\n                trace.append((round(used), int(ms)))\n"
      "            if f <= stop_at:\n                break\n    return best, used", "trace.append((round(used), int(ms)))")
print("patched:", G)
