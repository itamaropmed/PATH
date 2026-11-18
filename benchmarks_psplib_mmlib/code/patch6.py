"""Patch 6 (idempotent): PATH-MM multi-island bank (cfg ga_islands, default 1 = unchanged).
K independent GA populations (no migration, as in Hartmann's best configuration) share PATH's elite
archive; the hypergraph masters / pathway moves recombine elites across islands; master results are
injected into one island at a time (round robin)."""
s = open("path_mm.py").read()
if "ga_islands" in s:
    print("already"); raise SystemExit


def rep(old, new):
    global s
    assert s.count(old) == 1, old[:80]
    s = s.replace(old, new)


rep("    POP = [None]\n", "    POP = [None] * int(c.get(\"ga_islands\", 1))\n    _isl = [0]\n")
rep('''    def inject(ms_, st_, md_):
        if POP[0] is None:
            return''', '''    def inject(ms_, st_, md_):
        ii = _isl[0] % len(POP); _isl[0] += 1
        if POP[ii] is None:
            return''')
rep('''        for x in sorted(POP[0] + [ind], key=lambda z: z[0]):''', '''        for x in sorted(POP[ii] + [ind], key=lambda z: z[0]):''')
rep('''        POP[0] = out[:c.get("ga_pop", 40)]''', '''        POP[ii] = out[:c.get("ga_pop", 40)]''')
rep('''        _, cnt, P = mm_ga(ctx, units, seed=sd, pop=c.get("ga_pop", 40), use_fbi=c.get("bank_fbi", True), archive=arch,
                          stop_at=proof["lb"], init_pop=POP[0], leftshift=c.get("ga_ls", False),
                          improve=c.get("ga_improve", True))
        POP[0] = P
        bud.sgs(cnt); note()''', '''        K = len(POP)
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
        note()''')
open("path_mm.py", "w").write(s); print("patched path_mm (islands)")
