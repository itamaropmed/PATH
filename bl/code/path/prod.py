"""The production CP-SAT solve, step for step, with access to every solution; and exact full-schedule evaluation."""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.handler import (
    MIN_USEFUL_SOLVE_SECONDS,
    _remaining_budget,
    _run_initial_presolve,
    build_solver_model,
)
from rehabilitation_allocation.rehab_cpsat.model import billable_presolve, configured_presolve, priority_presolve
from rehabilitation_allocation.rehab_cpsat.model.objective import PRIORITY_TIER_SCALE
from rehabilitation_allocation.rehab_cpsat.model.variables import capture_session_hints
from utils.cpu_budget import USABLE_CPUS

from path.core import Instance, Pathway, attendance, sessions_from_values, split_solution
from path.master import CappedBillable, Lock


@dataclass
class FullModel:
    built: object
    proto: object
    var_index: dict[str, dict[str, int]]
    objective: object = None


def full_model(inst: Instance, built=None, objective=None) -> FullModel:
    """The production model of the instance (``built``, e.g. one carrying presolve locks, or a fresh one), scored by
    ``objective`` (its weighted objective by default)."""
    built = built or build_solver_model(inst.sched, inst.weights)
    var_index = {}
    for cid, sv in built.session_vars.items():
        idx = {'present': sv.present.Index(), 'start': sv.start.Index(), 'duration': sv.duration.Index()}
        if sv.provider is not None:
            idx['provider'] = sv.provider.Index()
        idx['attend'] = {pid: a.Index() for pid, a in attendance(sv).items()}
        var_index[cid] = idx
    return FullModel(built, built.model.Proto(), var_index, objective if objective is not None else built.weighted_objective)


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
            fix.update({a: int(pid in s.attendees) for pid, a in idx['attend'].items()})
        for i, v in fix.items():
            dom = m.Proto().variables[i].domain
            dom.clear()
            dom.extend([v, v])
    m.Minimize(fm.objective)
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
                             tuple(sorted(pid for pid, a in attendance(sv).items() if self.Value(a))))
            self.solutions.append((t, obj, vals))
        if self.on_solution is not None:
            self.on_solution(self)


@contextmanager
def recorded_locks(built):
    """Record every lexicographic lock production's presolve adds to its model, at the bound it adds it."""
    locks: list[Lock] = []
    capped_floor: list[int] = []
    solve_priority_tier = priority_presolve._solve_priority_tier
    lock_configured_tier = configured_presolve._lock_configured_tier
    maximize_and_floor = billable_presolve._maximize_and_floor

    def priority_tier(model, solver, priority, tier, budget):
        proven = solve_priority_tier(model, solver, priority, tier, budget)
        if proven:
            locks.append(Lock(priority, ('fulfillment',), solver.Value(tier.shortfall), len(built.billable_literals)))
        return proven

    def configured_tier(model, solver, tier, best, proven):
        floor = lock_configured_tier(model, solver, tier, best, proven)
        billable_days = len(built.billable_literals)
        if tier.is_billable_only:
            locks.append(Lock(None, ('billable_days',), PRIORITY_TIER_SCALE * (billable_days - floor), billable_days))
        elif proven or tier.has_billable or tier.is_optional_only:
            locks.append(Lock(tier.priority, tier.labels, best, billable_days))
        return floor

    def billable_floor(model, solver, terms, ceiling, label, budget):
        floor, proven = maximize_and_floor(model, solver, terms, ceiling, label, budget)
        if floor is not None and label == 'billable-days':
            locks.append(Lock(None, ('billable_days',), PRIORITY_TIER_SCALE * (ceiling - floor), ceiling))
        elif floor is not None and label == 'capped-billable-days':
            capped_floor.append(floor)
        elif floor is not None:
            raise NotImplementedError(f'presolve floor {label!r} has no pathway form')
        return floor, proven

    priority_presolve._solve_priority_tier = priority_tier
    configured_presolve._lock_configured_tier = configured_tier
    billable_presolve._maximize_and_floor = billable_floor
    try:
        yield locks, capped_floor
    finally:
        priority_presolve._solve_priority_tier = solve_priority_tier
        configured_presolve._lock_configured_tier = lock_configured_tier
        billable_presolve._maximize_and_floor = maximize_and_floor


def presolve_tiers(inst: Instance, total_budget: float, workers: int = USABLE_CPUS, billable_search=None):
    """Run production's lexicographic tiers on a fresh full model; return the locked model, its solver, its final
    objective, whether the chain was proven, the deadline, and the locks presolve placed. ``billable_search(built,
    maximize_and_floor)`` returns the search that replaces production's for its billable-days step."""
    built = build_solver_model(inst.sched, inst.weights)
    solver = cp_model.CpSolver()
    solver.parameters.symmetry_level = 2
    solver.parameters.num_search_workers = workers
    deadline = monotonic() + total_budget
    maximize_and_floor = billable_presolve._maximize_and_floor
    if billable_search is not None:
        billable_presolve._maximize_and_floor = billable_search(built, maximize_and_floor)
    try:
        with recorded_locks(built) as (locks, capped_floor):
            final_objective, proven = _run_initial_presolve(built, solver, total_budget, deadline)
    finally:
        billable_presolve._maximize_and_floor = maximize_and_floor
    capped = capped_billable(inst, built, capped_floor)
    if inst.sched.billable_days_floor is not None and capped is not None:
        n = len(built.billable_literals)
        locks.append(Lock(None, ('billable_days',), PRIORITY_TIER_SCALE * (n - inst.sched.billable_days_floor), n))
    return built, solver, final_objective, proven, deadline, tuple(locks), capped


def capped_billable(inst: Instance, built, recorded_floor: list[int]) -> CappedBillable | None:
    """The capped billable-day presolve as production placed it on ``built``: per-patient caps and the capped days each
    patient held, read from its named variables, and the capped floor (the input's known floor or the one found)."""
    caps, held = {}, {}
    for variable in built.model.Proto().variables:
        if variable.name.startswith('capped_billable_deficit_'):
            held[variable.name.removeprefix('capped_billable_deficit_')] = variable.domain[-1]
        elif variable.name.startswith('capped_billable_'):
            caps[variable.name.removeprefix('capped_billable_')] = variable.domain[-1]
    if not caps:
        return None
    floors = [f for f in (inst.sched.capped_billable_days_floor, *recorded_floor) if f is not None]
    return CappedBillable(caps, max(floors) if floors else None, held)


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
