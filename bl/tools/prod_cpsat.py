"""Run production's Beit Loewenstein CP-SAT solve on one converted input, with a chosen seed and core count.

Calls production's own runner (`run_bl_cpsat.run`) unchanged. Only two things are added from outside:
every CP-SAT solve gets `random_seed=<seed>`, and each solve's improving solutions and final status are logged.
Writes <out>/progress.log, phases.json, result.json, response.json (production's RehabilitationResponse),
and stdout.txt (production's KPI report). Objective = the final weighted phase's objective (lower is better).
"""

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

SOLUTION_LINE = re.compile(r'^#(\d+)\s+([\d.]+)s best:(-?[\d.eE+]+)')
BOUND_LINE = re.compile(r'^#Bound\s+([\d.]+)s best:\S+\s+next:\[(-?[\d.eE+]+)')


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('out')
    ap.add_argument('--seconds', type=int, default=7200)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--cores', type=int, default=16)
    a = ap.parse_args()

    os.environ['SOLVER_CPU_BUDGET'] = str(a.cores)
    os.environ['MAX_REHAB_SOLVER_TIME'] = str(a.seconds)
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    shutil.copyfile(a.input, os.path.join(a.out, 'input.json'))

    from ortools.sat.python import cp_model

    t0 = time.monotonic()
    log = open(os.path.join(a.out, 'progress.log'), 'a', buffering=1)
    phases: list[dict] = []
    original_solve = cp_model.CpSolver.solve

    def say(msg: str) -> None:
        log.write(f'{time.monotonic() - t0:8.1f}s {msg}\n')

    def seeded_solve(self, model, solution_callback=None):
        idx = len(phases)
        self.parameters.random_seed = a.seed
        self.parameters.log_search_progress = True
        self.parameters.log_to_stdout = False

        def on_log(line: str) -> None:
            m = SOLUTION_LINE.match(line)
            if m:
                say(f'phase {idx}: objective {float(m.group(3))}')

        self.log_callback = on_log
        start = time.monotonic()
        say(f'phase {idx}: start, workers={self.parameters.num_workers or self.parameters.num_search_workers}, '
            f'limit={self.parameters.max_time_in_seconds:.0f}s')
        status = original_solve(self, model, solution_callback)
        found = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        rec = {'phase': idx, 'start': start - t0, 'wall': time.monotonic() - start,
               'status': self.status_name(status),
               'objective': self.objective_value if found else None,
               'bound': self.best_objective_bound if found else None}
        phases.append(rec)
        say(f'phase {idx}: end {rec}')
        return status

    cp_model.CpSolver.solve = seeded_solve

    from rehabilitation_allocation.scripts.run_bl_cpsat import run

    say(f'config {vars(a)}')
    stdout = sys.stdout
    with open(os.path.join(a.out, 'stdout.txt'), 'w') as report:
        sys.stdout = report
        try:
            run(Path(a.input), None, a.seconds, None, Path(a.out, 'response.json'), allow_exclusions=True)
        finally:
            sys.stdout = stdout
    final = phases[-1] if phases else {}
    result = {'config': vars(a), 'elapsed': time.monotonic() - t0, 'final': final.get('objective'),
              'final_bound': final.get('bound'), 'final_status': final.get('status'), 'phases': phases}
    try:
        resp = json.load(open(os.path.join(a.out, 'response.json')))
        result['response_objective'] = resp.get('objective')
    except (OSError, ValueError):
        pass
    json.dump(phases, open(os.path.join(a.out, 'phases.json'), 'w'), indent=1)
    json.dump(result, open(os.path.join(a.out, 'result.json'), 'w'), indent=1)
    say(f'done: final {result["final"]} ({result["final_status"]}), response {result.get("response_objective")}')


if __name__ == '__main__':
    main()
