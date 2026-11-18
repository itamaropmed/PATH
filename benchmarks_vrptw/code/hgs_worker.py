"""PyVRP 0.11.3 = the HGS genetic algorithm of the PyVRP paper (run in venv_hgs). Prints one JSON line."""
import sys, json, time, pyvrp
from pyvrp.stop import MaxRuntime
path, T, seed = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
t0 = time.perf_counter()
data = pyvrp.read(path, round_func='dimacs')
res = pyvrp.solve(data, MaxRuntime(max(0.01, T - (time.perf_counter() - t0))), seed=seed, collect_stats=True)
el = time.perf_counter() - t0
best = res.best; routes = None
if best.is_feasible():
    routes = [[int(i) for i in r.visits()] for r in best.routes()]
tr, acc, b = [], 0.0, float('inf')
try:
    st = res.stats
    for dt, fs in zip(st.runtimes, st.feas_stats):
        acc += dt
        if fs.size > 0 and fs.best_cost < b - 0.5: b = fs.best_cost; tr.append((round(acc, 3), int(b)))
except Exception as ex:
    pass
print(json.dumps(dict(routes=routes, time=el, trace=tr, iters=res.num_iterations)))
