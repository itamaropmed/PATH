"""Patch 4 (idempotent): PATH-MM GA engine options (defaults = unchanged behaviour).
mm_ga(leftshift=True): Hartmann's single-pass multi-mode left shift after decoding, without inheritance
(the genotype keeps the decoder's modes; fitness/archive use the shifted schedule) -- counted as part of
the same schedule, exactly as in Hartmann's GA.
path_mm: cfg ga_ls / ga_pop / ga_improve passed to the bank GA."""
G = []


def patch(fn, old, new, guard):
    s = open(fn).read()
    if guard in s:
        return
    assert s.count(old) == 1, (fn, old[:70])
    open(fn, "w").write(s.replace(old, new)); G.append(fn)


patch("mm_core.py", "init_pop=None, lamarck=True, trace=None):", "init_pop=None, lamarck=True, trace=None, leftshift=False):", "trace=None, leftshift=False")
patch("mm_core.py",
      "        st, md2, ms, ex = ctx.decode(lst, md, improve)\n        cnt += 1\n        if use_fbi and ex == 0:",
      "        st, md2, ms, ex = ctx.decode(lst, md, improve)\n        cnt += 1\n        md_gen = md2\n"
      "        if leftshift and ex == 0:\n"
      "            from hartmann_mm import mm_leftshift\n"
      "            st, md2 = mm_leftshift(lst, st, md2, I.durm, I.rreq, np.maximum(ctx.nreq, 0), I.rcap, ctx.ncap,\n"
      "                                   I.pptr, I.pidx, I.nm.astype(np.int64), I.T)\n"
      "            ms = int(ms_of(st, md2, I.durm))\n"
      "        if use_fbi and ex == 0:", "md_gen = md2")
patch("mm_core.py",
      "        return (f, lst, md2 if lamarck else md, st, ms, ex)",
      "        return (f, lst, (md_gen if leftshift else md2) if lamarck else md, st, ms, ex)", "(md_gen if leftshift else md2)")
patch("path_mm.py",
      "        _, cnt, P = mm_ga(ctx, units, seed=sd, pop=40, use_fbi=c.get(\"bank_fbi\", True), archive=arch,\n                          stop_at=proof[\"lb\"], init_pop=POP[0])",
      "        _, cnt, P = mm_ga(ctx, units, seed=sd, pop=c.get(\"ga_pop\", 40), use_fbi=c.get(\"bank_fbi\", True), archive=arch,\n"
      "                          stop_at=proof[\"lb\"], init_pop=POP[0], leftshift=c.get(\"ga_ls\", False),\n"
      "                          improve=c.get(\"ga_improve\", True))", "ga_ls")
patch("path_mm.py", "        POP[0] = out[:40]\n", "        POP[0] = out[:c.get(\"ga_pop\", 40)]\n", "out[:c.get(\"ga_pop\"")
print("patched:", G)
