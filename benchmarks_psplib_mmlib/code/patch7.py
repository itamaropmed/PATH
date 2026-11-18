"""Patch 7 (idempotent): PATH single-mode annealing intensification (cfg sa_frac, default 0 = unchanged).
A fraction sa_frac of the budget (schedules, or seconds in the time protocol) is reserved; PATH runs its
normal phases on the rest, then a Bouleimen-Lecocq annealing starts from PATH's incumbent activity list
(shift neighbourhood, reheating to the best) and spends the reserve. Every SA schedule is counted."""
s = open("baselines.py").read()
if "lst0=None" not in s:
    old = "def sa_bl(inst, budget, seed=0, stop_at=0, alpha=0.9, trace=None):"
    assert s.count(old) == 1
    s = s.replace(old, "def sa_bl(inst, budget, seed=0, stop_at=0, alpha=0.9, trace=None, lst0=None):")
    old = "    st, ms, cnt, ntr = sa_bl_kernel(lft_list(inst), inst.dur,"
    assert s.count(old) == 1
    s = s.replace(old, "    st, ms, cnt, ntr = sa_bl_kernel(lft_list(inst) if lst0 is None else np.asarray(lst0, np.int32), inst.dur,")
    open("baselines.py", "w").write(s); print("patched baselines.sa_bl(lst0)")

p = open("path_v3.py").read()
if "sa_frac" not in p:
    old = "    bud = Budget(T=T, B=B)\n"
    assert p.count(old) == 1
    p = p.replace(old, old +
        "    _saf = float(cfg.get(\"sa_frac\", 0.0)); _sa_units = 0; _sa_secs = 0.0\n"
        "    if _saf > 0 and B is not None:\n"
        "        _sa_units = int(B * _saf); B = B - _sa_units; bud.B = B\n"
        "    elif _saf > 0 and T is not None:\n"
        "        _sa_secs = T * _saf; T = T - _sa_secs; bud.T = T\n")
    old = "    ms, st = best()\n    assert check_feasible(inst, st)\n"
    assert p.count(old) == 1
    p = p.replace(old,
        "    if _saf > 0 and best()[0] > proof[\"lb\"]:\n"
        "        from baselines import sa_bl\n"
        "        if B is not None:\n"
        "            B = B + _sa_units; bud.B = B\n"
        "            units = int(bud.left_units())\n"
        "        else:\n"
        "            units = int(_sa_secs * bud.rate) if bud.rate else int(_sa_secs * measure_rate(inst))\n"
        "        if units >= 10:\n"
        "            _, inc = best()\n"
        "            tr_sa = []\n"
        "            st_sa, ms_sa, cnt_sa = sa_bl(inst, units, seed=seed * 7919 + 17, stop_at=proof[\"lb\"],\n"
        "                                         lst0=list_from_schedule(inc, inst.dur), trace=tr_sa)\n"
        "            for c_, m_ in tr_sa:\n"
        "                if not hist or m_ < hist[-1][1]:\n"
        "                    hist.append((round(time.time() - t0, 3), int(m_), int(bud.used + c_)))\n"
        "            bud.sgs(cnt_sa); arch.add(int(ms_sa), st_sa); note()\n"
        "    elif _saf > 0 and B is not None:\n"
        "        B = B + _sa_units; bud.B = B\n"
        + old)
    open("path_v3.py", "w").write(p); print("patched path_v3 (sa_frac)")
