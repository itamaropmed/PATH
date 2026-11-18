import sys
def patch(p, reps):
    s=open(p).read()
    for a,b in reps:
        if b in s and a not in s: continue
        assert s.count(a)==1,(p,a[:60]); s=s.replace(a,b)
    open(p,'w').write(s)
patch('path_v3.py',[
("        self.used = 0.0\n        self.rate = None\n",
 "        self.used = 0.0\n        self.rate = None\n        self.deadline = None          # optional wall-clock cap (equal-time protocol)\n"),
("    def left_units(self):\n        return self.B - self.used",
 "    def left_units(self):\n        u = self.B - self.used\n        if self.deadline is not None:\n            u = min(u, (self.deadline - time.time()) * self.rate)\n        return u")])
patch('path_mm.py',[
("def run(I, B, seed=0, cfg=FROZEN_MM):\n    c = dict(cfg)\n    ctx = MMCtx(I)\n    bud = Budget(B=B)\n    bud.rate = mm_rate(ctx)                       # calibration only, not charged\n",
 "def run(I, B, seed=0, cfg=FROZEN_MM, wall=None):\n    \"\"\"wall: optional wall-clock seconds (equal-time protocol); B is then set to\n    wall x rate and the budget also stops at the wall-clock deadline.\"\"\"\n    c = dict(cfg)\n    ctx = MMCtx(I)\n    bud = Budget(B=B)\n    bud.rate = mm_rate(ctx)                       # calibration only, not charged\n    if wall is not None:\n        # equal-time protocol: the deadline starts now, and one unit is re-calibrated to the\n        # wall-clock cost of one GA individual (decode + Python overhead), so that the\n        # phase split planned in units matches wall-clock time; CP-SAT time is charged\n        # at the same rate. The calibration itself consumes wall time.\n        bud.deadline = time.time() + wall\n        tc = time.time(); mm_ga(ctx, 200, seed=seed + 5, pop=40)\n        bud.rate = 200.0 / max(1e-6, time.time() - tc)\n        B = int(max(1.0, bud.deadline - time.time()) * bud.rate); bud.B = B\n")])
patch('mm_core.py',[
("def mm_sa(ctx: MMCtx, budget, seed=0, stop_at=0, alpha=0.9, co=0.5, ci=0.25, p0=0.5,\n          improve=False, reheat=1e-3):",
 "def mm_sa(ctx: MMCtx, budget, seed=0, stop_at=0, alpha=0.9, co=0.5, ci=0.25, p0=0.5,\n          improve=False, reheat=1e-3, deadline=None):"),
("    while cnt < budget and best[0] > stop_at:\n        for _ in range(max(1, int(co * I.n))):                # outer: mode moves\n            if cnt >= budget:\n                break",
 "    import time as _time\n    while cnt < budget and best[0] > stop_at:\n        if deadline is not None and _time.time() > deadline:\n            break\n        for _ in range(max(1, int(co * I.n))):                # outer: mode moves\n            if cnt >= budget or (deadline is not None and _time.time() > deadline):\n                break"),
("def mm_gnn(ctx: MMCtx, net, budget, seed=0, stop_at=0, rate=None, tau=1.0):",
 "def mm_gnn(ctx: MMCtx, net, budget, seed=0, stop_at=0, rate=None, tau=1.0, deadline=None):"),
("    while used + 1 <= budget:\n        lst = pl_sample(sc, I.pptr, I.pidx, I.sptr, I.sidx, tau, k == 0)\n        st, md, ms, ex = ctx.decode_look(lst)",
 "    while used + 1 <= budget:\n        if deadline is not None and _t.time() > deadline:\n            break\n        lst = pl_sample(sc, I.pptr, I.pidx, I.sptr, I.sidx, tau, k == 0)\n        st, md, ms, ex = ctx.decode_look(lst)")])
patch('hartmann_mm.py',[
("            inherit=False, init_repair=True, dedup=False, stop_at=None):",
 "            inherit=False, init_repair=True, dedup=False, stop_at=None, deadline=None):"),
("    share = [budget // islands + (1 if i < budget % islands else 0) for i in range(islands)]\n    for isl in range(islands):\n        lim = cnt + share[isl]\n",
 "    import time as _time\n    t_start = _time.time()\n    share = [budget // islands + (1 if i < budget % islands else 0) for i in range(islands)]\n    for isl in range(islands):\n        lim = cnt + share[isl]\n        dl = None if deadline is None else t_start + (deadline - t_start) * (isl + 1) / islands\n        up = (lambda: False) if dl is None else (lambda: _time.time() > dl)\n"),
("        while cnt < lim:\n            if stop_at is not None and best[0] <= stop_at:\n                break",
 "        while cnt < lim and not up():\n            if stop_at is not None and best[0] <= stop_at:\n                break"),
("                    if cnt >= lim:\n                        break\n                    c, q2 = crossover2_cuts(mo[1], fa[1])",
 "                    if cnt >= lim or up():\n                        break\n                    c, q2 = crossover2_cuts(mo[1], fa[1])")])
print("ok")
