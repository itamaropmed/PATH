"""Patch 12 (idempotent): PATH-MM final full-model CP-SAT polish (cfg cp_frac, default 0 = unchanged).
A fraction cp_frac of the budget (schedule units, or wall-clock seconds in the equal-time protocol) is reserved;
PATH runs its normal phases on the rest; then CP-SAT solves the complete multi-mode model with PATH's incumbent as
hint and horizon (single worker). Its time is charged at the instance SGS rate; a solve that overruns the budget
is discarded (same strict rule as PATH's masters). An optimal status / bound tightens PATH's proof bound."""
s = open("path_mm.py").read()
if "cp_frac" in s:
    print("already"); raise SystemExit
a = "    t0 = time.time()\n    rng = np.random.default_rng(seed)\n    seed_numba(seed + 11)\n    arch = MMArchive(400)\n"
assert s.count(a) == 1
s = s.replace(a, "    _cpf = float(c.get(\"cp_frac\", 0.0)); _cp_units = 0; _cp_secs = 0.0\n"
                 "    if _cpf > 0:\n"
                 "        _cp_units = int(B * _cpf); B = B - _cp_units; bud.B = B\n"
                 "        if wall is not None:\n"
                 "            _cp_secs = _cpf * max(0.0, bud.deadline - time.time()); bud.deadline -= _cp_secs\n" + a)
e = "    ms, st, md = best()\n    assert st is not None and ctx.feasible(st, md)\n    assert bud.used <= B + 1e-6, (bud.used, B)\n"
assert s.count(e) == 1
s = s.replace(e,
    "    if _cpf > 0:\n"
    "        B = B + _cp_units; bud.B = B\n"
    "        if wall is not None:\n"
    "            bud.deadline += _cp_secs\n"
    "        b = best()\n"
    "        if b[1] is not None and b[0] > proof[\"lb\"]:\n"
    "            tl = 0.95 * bud.left_units() / bud.rate\n"
    "            if wall is not None:\n"
    "                tl = min(tl, bud.deadline - time.time())\n"
    "            if tl > 0.003:\n"
    "                from mm_core import cp_solve_mm\n"
    "                ts = time.time()\n"
    "                r = cp_solve_mm(I, tl=tl, workers=1, ub=int(b[0]), hint=(b[1], b[2]), seed=seed)\n"
    "                bud.secs(time.time() - ts)\n"
    "                if bud.used > B:\n"
    "                    bud.used = float(B)          # strict: an overrunning solve is discarded\n"
    "                elif r[\"ms\"] is not None and ctx.feasible(r[\"st\"], r[\"md\"]):\n"
    "                    arch.add(int(r[\"ms\"]), r[\"st\"], r[\"md\"]); note()\n"
    "                    if r[\"status\"] == \"OPTIMAL\":\n"
    "                        proof[\"lb\"] = max(proof[\"lb\"], int(r[\"ms\"]))\n"
    "                    elif r[\"lb\"] is not None and r[\"lb\"] > 0:\n"
    "                        proof[\"lb\"] = max(proof[\"lb\"], int(r[\"lb\"]))\n" + e)
open("path_mm.py", "w").write(s); print("path_mm: cp_frac polish")
