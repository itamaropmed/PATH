"""Write a schedule as production would serve it, and check it in the production model.

The schedule is fixed in a fresh production model (every session's presence, start, length, provider and
joint attendance); production's weighted objective is solved over what is left (rest-shift placement) and
production's own response builder writes output.json, with its violation stats.
"""

from __future__ import annotations

import json
import os

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.handler import build_solver_model
from rehabilitation_allocation.rehab_cpsat.results import build_rehab_response, solver_metadata

from path.core import Instance, Session, attendance

VIOLATION_KEYS = (
    'mandatory_violations', 'not_with_violations', 'group_capacity_violations', 'weekly_capacity_violations',
    'max_treatments_with_gym_violations', 'provider_overlap_violations', 'admin_meeting_overlap_violations',
    'provider_time_window_violations',
)


def sessions_from_vals(inst: Instance, vals: dict) -> list[Session]:
    out = []
    for cid, (start, dur, pidx, att) in vals.items():
        out.append(Session(cid, start, dur, inst.provider_by_index[pidx] if pidx is not None else None, tuple(att)))
    return out


def sessions_from_pathways(pathways: dict) -> list[Session]:
    return [s for p in pathways.values() for s in p.sessions]


def _count(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, (list, dict)):
        return len(v)
    return 0


def export_schedule(inst: Instance, sessions: list[Session], out_dir: str, expected_objective: float | None,
                    seconds: float = 120.0, workers: int = 16, meta: dict | None = None) -> dict:
    built = build_solver_model(inst.sched, inst.weights)
    proto = built.model.Proto()
    chosen = {s.cand_id: s for s in sessions}

    def fix(var, val):
        i = var.Index()
        if i < 0:
            i, val = -i - 1, 1 - val
        dom = proto.variables[i].domain
        dom.clear()
        dom.extend([val, val])

    for cid, sv in built.session_vars.items():
        s = chosen.get(cid)
        fix(sv.present, 1 if s else 0)
        if s is None:
            continue
        fix(sv.start, s.start)
        fix(sv.duration, s.duration)
        if sv.provider is not None and s.provider is not None:
            fix(sv.provider, inst.sched.providers[s.provider].index)
        for pid, att in attendance(sv).items():
            fix(att, 1 if pid in s.attendees else 0)
    built.model.Minimize(built.weighted_objective)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = workers
    solver.parameters.max_time_in_seconds = seconds
    status = solver.Solve(built.model)
    status_name = solver.StatusName(status)
    check = {'status': status_name, 'expected_objective': expected_objective, 'sessions': len(sessions)}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        check['production_objective'] = solver.ObjectiveValue()
        check['matches'] = expected_objective is None or abs(solver.ObjectiveValue() - expected_objective) < 1e-6
        resp = build_rehab_response(status, solver, built.sched, built.session_vars, inst.rehab_input,
                                    built.shift_placements, built.report, tuple(built.reserved_sessions))
        body = json.loads(resp.model_dump_json()) if hasattr(resp, 'model_dump_json') else resp
        body.setdefault('objective', {
            'objective_value': solver.ObjectiveValue(),
            'total_unfulfilled': float(sum(solver.Value(v) for v in built.report.values())),
        })
        md = {**solver_metadata(solver), **(meta or {})}
        lb = (meta or {}).get('run_best_bound')
        md['best_bound'] = lb
        md['optimality_gap'] = None if lb is None else abs(solver.ObjectiveValue() - lb) / max(abs(solver.ObjectiveValue()), 1e-9)
        body['optimization_metadata'] = md
        stats = body.get('stats') or {}
        check['violations'] = {k: _count(stats[k].get('violations') if isinstance(stats[k], dict) else stats[k])
                               for k in VIOLATION_KEYS if k in stats}
        check['feasible'] = check['matches'] and not any(check['violations'].values())
        with open(os.path.join(out_dir, 'output.json'), 'w') as f:
            json.dump(body, f)
    else:
        check['matches'] = False
        check['feasible'] = False
    with open(os.path.join(out_dir, 'schedule.json'), 'w') as f:
        json.dump([s.__dict__ for s in sorted(sessions, key=lambda s: s.cand_id)], f)
    with open(os.path.join(out_dir, 'feasibility.json'), 'w') as f:
        json.dump(check, f, indent=1)
    return check
