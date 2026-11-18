"""Patch 5 (idempotent): deadlines for the equal-time protocol.
- Hartmann MM-GA restart scheme: with a deadline, new islands start until the time limit (paper, Sec. 3:
  'if GEN generations have been completed and the time limit has not yet been met, we skip to the next
  island and start a new evolution'); each island stops at the global deadline.
- single-mode GNN sampling: optional deadline."""
G = []


def patch(fn, old, new, guard):
    s = open(fn).read()
    if guard in s:
        return
    assert s.count(old) == 1, (fn, old[:70])
    open(fn, "w").write(s.replace(old, new)); G.append(fn)


patch("hartmann_mm.py",
      "        dl = None if deadline is None else t_start + (deadline - t_start) * (isl + 1) / islands\n",
      "        dl = None if deadline is None else (deadline if restart else t_start + (deadline - t_start) * (isl + 1) / islands)\n"
      "        if restart and deadline is not None and _time.time() >= deadline:\n            break\n",
      "(deadline if restart else")
patch("baselines.py", "def gnn_run_np(net, inst, budget, seed=0, stop_at=0, rate=None, tau=1.0, trace=None):",
      "def gnn_run_np(net, inst, budget, seed=0, stop_at=0, rate=None, tau=1.0, trace=None, deadline=None):", "trace=None, deadline=None):")
patch("baselines.py",
      "    best_ms, best_st, k = 10 ** 9, None, 0\n    while used + 1 <= budget:\n",
      "    best_ms, best_st, k = 10 ** 9, None, 0\n    while used + 1 <= budget:\n        if deadline is not None and k > 0 and time.time() > deadline:\n            break\n"
      "",
      "if deadline is not None and k > 0 and time.time() > deadline")
print("patched:", G)
