"""Lower bound on unfilled P3 shifts from the exact production model: every assignment decision free, P1 and P2 held
at their proven optimum, uncovered P3 minimized by CP-SAT from the best known schedule. Logs the best bound."""
import json
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent / 'path')]
from hx_cpsat import Graph, Translator  # noqa: E402
from hx_lns import to_assignment  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402

model_dir, start, out, seconds, workers = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4]), int(sys.argv[5])
out.mkdir(parents=True, exist_ok=True)
t0 = time.monotonic()
g = Graph(model_dir)
a, _ = to_assignment(g, json.loads(start.read_text()))
vals = g.evaluate(a)
free = set(g.decision_of)
nodes = g.dirty(free)
tr = Translator(g, vals, free, a)
tr.translate(nodes)
print(f'built {time.monotonic() - t0:.0f}s, {len(nodes)} expressions', flush=True)
idx = dict(zip(g.objective_names, g.objectives))
for name, limit in (('total_uncovered_shifts_priority_1', 1), ('total_uncovered_shifts_priority_2', 22)):
    tr.m.Add(tr.expr(tr.lin_of(idx[name])) <= limit * tr.lin_of(idx[name]).scale)
target = tr.lin_of(idx['total_uncovered_shifts_priority_3'])
tr.m.Minimize(tr.expr(target))


class Log(cp_model.CpSolverSolutionCallback):
    def __init__(self):
        super().__init__()

    def on_solution_callback(self):
        print(f'[{time.monotonic() - t0:.0f}s] solution {self.ObjectiveValue() / target.scale} '
              f'bound {self.BestObjectiveBound() / target.scale}', flush=True)


s = cp_model.CpSolver()
s.parameters.max_time_in_seconds = seconds
s.parameters.num_workers = workers
s.parameters.log_search_progress = True
st = s.Solve(tr.m, Log())
res = {'status': s.StatusName(st), 'best': s.ObjectiveValue() / target.scale, 'bound': s.BestObjectiveBound() / target.scale,
       'wall_s': round(time.monotonic() - t0)}
print(res, flush=True)
(out / 'result.json').write_text(json.dumps(res))
