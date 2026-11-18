"""Add optional convergence traces to SAGA and the Hartmann MM-GA (behaviour unchanged when trace=None),
and make the data path configurable. Idempotent."""
import os, sys
d = sys.argv[1]


def patch(fn, old, new, guard):
    p = os.path.join(d, fn); s = open(p).read()
    if guard in s:
        return
    assert s.count(old) == 1, (fn, old[:60])
    open(p, "w").write(s.replace(old, new))
    print("patched", fn)


# SAGA (single mode)
patch("saga.py", "         init_pop=None):", "         init_pop=None, trace=None):", "init_pop=None, trace=None")
patch("saga.py",
      "        ms = int(makespan(st, inst.dur))\n        if archive is not None:",
      "        ms = int(makespan(st, inst.dur))\n"
      "        if trace is not None and (not trace or ms < trace[-1][1]):\n"
      "            trace.append((cnt, ms, _t.time()))\n"
      "        if archive is not None:", "trace.append((cnt, ms, _t.time()))")
# Hartmann multi-mode GA
patch("hartmann_mm.py", "stop_at=None, deadline=None):\n    \"\"\"ls:", "stop_at=None, deadline=None, trace=None):\n    \"\"\"ls:", "deadline=None, trace=None")
patch("hartmann_mm.py",
      "            best = (f, st.copy(), md2.copy(), ms, ex)\n",
      "            best = (f, st.copy(), md2.copy(), ms, ex)\n"
      "        if trace is not None and ex == 0 and (not trace or ms < trace[-1][1]):\n"
      "            trace.append((cnt, ms, __import__('time').time()))\n", "trace.append((cnt, ms, __import__")
# data path
p = os.path.join(d, "bench_data.py"); s = open(p).read()
if "PB_DATA" not in s:
    lines = s.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("DATA = "))
    lines[i] = 'DATA = os.environ.get("PB_DATA", os.path.expanduser("~/PATH_Benchmarks/benchmarks/pp/data"))'
    open(p, "w").write("\n".join(lines)); print("patched bench_data.py")
