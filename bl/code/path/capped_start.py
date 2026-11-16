"""A starting schedule for weekly day caps that may be exceeded: CP-SAT maximises capped billable days on the full
model, holds that total, then maximises all billable days for a short time. Production's capped presolve, run once.
"""

from __future__ import annotations

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.baseline import replace_hints_with_solution
from rehabilitation_allocation.rehab_cpsat.stall_stop import solve_with_stall_stop

from path.lns import W, read_solution


def capped_start(seconds: float, stall: float, total_seconds: float, total_stall: float, seed: int, say=print):
    """Return (schedule, capped days, billable days, capped proven); W must be initialised with the input."""
    m = cp_model.CpModel()
    m.Proto().copy_from(W['proto'])
    literals = [m.GetBoolVarFromProtoIndex(i) for i in W['lits']]
    counted = []
    for pid, cap in W['caps'].items():
        c = m.NewIntVar(0, cap, f'start_capped_{pid}')
        m.Add(c <= sum(m.GetBoolVarFromProtoIndex(i) for i in W['lits_by_patient'].get(pid, ())))
        counted.append(c)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = W.get('workers', 16)
    solver.parameters.max_memory_in_mb = 200_000
    solver.parameters.random_seed = seed
    m.Maximize(sum(counted))
    budget = seconds
    while True:
        solver.parameters.max_time_in_seconds = budget
        status = solve_with_stall_stop(solver, m, stall)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        say(f'capped start: no schedule in {budget:.0f}s; retrying with {2 * budget:.0f}s')
        budget *= 2
    capped = sum(solver.Value(c) for c in counted)
    proven = status == cp_model.OPTIMAL
    say(f'capped start: capped {capped} ({solver.StatusName(status)}, bound {solver.BestObjectiveBound():.0f}, '
        f'{solver.WallTime():.0f}s), billable {sum(solver.Value(v) for v in literals)}')
    m.Add(sum(counted) >= capped)
    replace_hints_with_solution(m, solver)
    vals = read_solution(solver, m)
    m.Maximize(sum(literals))
    solver.parameters.max_time_in_seconds = total_seconds
    status = solve_with_stall_stop(solver, m, total_stall)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        vals = read_solution(solver, m)
    billable = sum(solver.Value(v) for v in literals) if status in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None
    say(f'capped start: billable {billable} ({solver.StatusName(status)}, {solver.WallTime():.0f}s)')
    return vals, capped, billable, proven
