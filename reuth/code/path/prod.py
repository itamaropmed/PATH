"""The production CP-SAT solve, step for step, with access to every solution; and exact full-schedule evaluation."""

from __future__ import annotations

import time
from dataclasses import dataclass
from time import monotonic

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.handler import (
    MIN_USEFUL_SOLVE_SECONDS,
    _remaining_budget,
    _run_initial_presolve,
    build_solver_model,
)
from rehabilitation_allocation.rehab_cpsat.model.variables import capture_session_hints
from utils.cpu_budget import USABLE_CPUS

from path.core import Instance, Pathway, sessions_from_values, split_solution


@dataclass
class FullModel:
    built: object
    proto: object
    var_index: dict[str, dict[str, int]]


def full_model(inst: Instance) -> FullModel:
    built = build_solver_model(inst.sched)
    var_index = {}
    for cid, sv in built.session_vars.items():
        idx = {'present': sv.present.Index(), 'start': sv.start.Index(), 'duration': sv.duration.Index()}
        if sv.provider is not None:
            idx['provider'] = sv.provider.Index()
        var_index[cid] = idx
    return FullModel(built, built.model.Proto(), var_index)


def evaluate_schedule(inst: Instance, fm: FullModel, pathways: dict, seconds: float = 60.0, workers: int = 8):
    """Fix every candidate to the chosen pathways in the full production model; return (status, objective, solver)."""
    chosen = {s.cand_id: s for p in pathways.values() for s in p.sessions}
    m = cp_model.CpModel()
    m.Proto().copy_from(fm.proto)
    for cid, idx in fm.var_index.items():
        s = chosen.get(cid)
        fix = {idx['present']: 1 if s else 0}
        if s is not None:
            fix[idx['start']] = s.start
            fix[idx['duration']] = s.duration
            if 'provider' in idx and s.provider is not None:
                fix[idx['provider']] = inst.sched.providers[s.provider].index
        for i, v in fix.items():
            dom = m.Proto().variables[i].domain
            dom.clear()
            dom.extend([v, v])
    m.Minimize(fm.built.weighted_objective)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = workers
    solver.parameters.max_time_in_seconds = seconds
    status = solver.Solve(m)
    obj = solver.ObjectiveValue() if status in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None
    return solver.StatusName(status), obj, solver


class Harvester(cp_model.CpSolverSolutionCallback):
    """Records every improving final-phase solution: (time, objective, per-cand values)."""

    def __init__(self, built, t0: float, keep_values: bool = True, on_solution=None):
        super().__init__()
        self.built = built
        self.t0 = t0
        self.keep_values = keep_values
        self.on_solution = on_solution
        self.trace: list[tuple[float, float, float]] = []
        self.solutions: list[tuple[float, float, dict]] = []

    def on_solution_callback(self):
        t = time.monotonic() - self.t0
        obj, bound = self.ObjectiveValue(), self.BestObjectiveBound()
        self.trace.append((t, obj, bound))
        if self.keep_values:
            vals = {}
            for cid, sv in self.built.session_vars.items():
                if not self.Value(sv.present):
                    continue
                vals[cid] = (self.Value(sv.start), self.Value(sv.duration),
                             self.Value(sv.provider) if sv.provider is not None else None,
                             tuple(sorted(pid for pid, a in sv.required_attendance.items() if self.Value(a))))
            self.solutions.append((t, obj, vals))
        if self.on_solution is not None:
            self.on_solution(self)


def presolve_tiers(inst: Instance, total_budget: float, workers: int = USABLE_CPUS):
    """Run production's lexicographic tiers on a fresh full model; return (built, solver, final objective expr)."""
    built = build_solver_model(inst.sched)
    solver = cp_model.CpSolver()
    solver.parameters.symmetry_level = 2
    solver.parameters.num_search_workers = workers
    deadline = monotonic() + total_budget
    final_objective, proven = _run_initial_presolve(built, solver, total_budget, deadline)
    return built, solver, final_objective, proven, deadline


def final_phase(built, solver, final_objective, seconds: float, harvester: Harvester | None = None, hints=None):
    model = built.model
    model.Minimize(final_objective)
    if hints is not None:
        model.ClearHints()
        for var, val in hints:
            model.AddHint(var, val)
    solver.parameters.max_time_in_seconds = max(seconds, MIN_USEFUL_SOLVE_SECONDS)
    status = solver.Solve(model, harvester) if harvester is not None else solver.Solve(model)
    return status


def solution_to_pathways(inst: Instance, vals: dict, source: str) -> dict:
    from path.core import Session, make_pathway
    out = {}
    for key, cs in inst.by_pd.items():
        sessions = []
        for c in cs:
            v = vals.get(c.id)
            if v is None:
                continue
            start, dur, pidx, att = v
            sessions.append(Session(c.id, start, dur, inst.provider_by_index[pidx] if pidx is not None else None, att))
        p = make_pathway(inst, key, tuple(sessions), source)
        if p is not None:
            out[key] = p
    return out
