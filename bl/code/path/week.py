"""Patient-week columns for Beit Loewenstein: one column is one patient's whole week.

Every rule of production's model that involves a single patient (weekly frequency caps, day caps, preferred days,
non-preferred billable floor, partial-day cap, weekly group caps, gaps, lunch, daily goal, provider policy) is
enforced inside the column by production's own model built on that patient's candidates alone. What couples
patients (therapist and leader time, equipment capacity, group instances and seats, therapist day rules, rest
shifts, the cross-patient billable floors) is left to the master.

The objective is separable by patient: production's weighted objective of a full schedule equals
    sum over patients of cost(column)  -  GROUP_CONSTANT
where cost is the patient-week sub-model's objective with its sessions fixed, and GROUP_CONSTANT is the sum over
groups of the seat coefficients production writes off as unseatable (``lightest_unseatable``).
"""

from __future__ import annotations

import dataclasses
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.candidates import SchedulingModel, raw_treatment_code
from rehabilitation_allocation.rehab_cpsat.handler import build_solver_model
from rehabilitation_allocation.rehab_cpsat.model.billable import billable_contribution_terms
from rehabilitation_allocation.rehab_cpsat.model.objective import unfulfilled_coefficient

from path.core import Instance, Session, attendance


@dataclass
class WeekModel:
    patient: str
    built: object
    proto: object
    var_index: dict[str, dict]
    days: tuple[int, ...]
    contribution: dict[int, object]


@dataclass
class Column:
    patient: str
    sessions: tuple[Session, ...]
    cost: float
    billable_days: int
    used_days: int
    occupancy: frozenset[tuple[int, int]] = frozenset()
    equipment: tuple[tuple[tuple[str, int], int], ...] = ()
    seats: tuple[str, ...] = ()
    delivered: tuple[tuple[tuple[int, int], int], ...] = ()
    load: tuple[tuple[int, int], ...] = ()
    billable_by_day: tuple[int, ...] = ()
    source: str = ''

    @property
    def signature(self) -> tuple:
        return (self.patient, tuple(sorted((s.cand_id, s.start, s.duration, s.provider, s.attendees)
                                           for s in self.sessions)))


def week_sched(inst: Instance, patient: str) -> SchedulingModel:
    sched = inst.sched
    cands = [c for (pid, _), cs in inst.by_pd.items() if pid == patient for c in cs]
    keys = {c.demand_key for c in cands}
    groups = {c.group_id for c in cands if c.is_group}
    return dataclasses.replace(
        sched,
        candidates=cands,
        providers={pid: dataclasses.replace(info, provider_shifts=()) for pid, info in sched.providers.items()},
        group_caps={g: (min(1, mx), mx) for g, (_mn, mx) in sched.group_caps.items() if g in groups},
        required_group_ids=frozenset(),
        must_schedule_keys=frozenset(k for k in sched.must_schedule_keys if k in keys or k[:2] in {x[:2] for x in keys}),
        capped_billable_days_floor=None,
        billable_days_floor=None,
        presolve_phases=None,
        warm_start_schedule=None,
        billable_presolve=False,
        capacity_rules=(),
    )


def week_model(inst: Instance, patient: str) -> WeekModel:
    cache = inst._sub_cache.setdefault('_week', {})
    if patient in cache:
        return cache[patient]
    built = build_solver_model(week_sched(inst, patient), inst.weights)
    var_index = {}
    for cid, sv in built.session_vars.items():
        idx = {'present': sv.present.Index(), 'start': sv.start.Index(), 'duration': sv.duration.Index()}
        if sv.provider is not None:
            idx['provider'] = sv.provider.Index()
        idx['attend'] = {pid: a.Index() for pid, a in attendance(sv).items()}
        var_index[cid] = idx
    days = tuple(sorted({d for (pid, d) in inst.by_pd if pid == patient}))
    contribution = {}
    for d in days:
        contribution[d] = sum(
            term
            for sv in built.session_vars.values()
            if sv.candidate.day == d and not sv.candidate.is_unlinked
            for term in billable_contribution_terms(built.model, built.sched, sv)
        )
    wm = WeekModel(patient, built, built.model.Proto(), var_index, days, contribution)
    cache[patient] = wm
    return wm


def group_constant(inst: Instance) -> float:
    """Sum over groups of the seat coefficients production's group term writes off as unseatable."""
    total = 0.0
    for gid, cs in inst.group_cands.items():
        coefficients = sorted(unfulfilled_coefficient(inst.weights, c.priority_multiplier) for c in cs)
        mx = inst.sched.group_caps.get(gid, (0, len(cs)))[1]
        total += sum(coefficients[: len(cs) - min(mx, len(cs))])
    return total


def _fixes(inst: Instance, wm: WeekModel, sessions) -> dict[int, int]:
    chosen = {s.cand_id: s for s in sessions}
    fixes = {}
    for cid, idx in wm.var_index.items():
        s = chosen.get(cid)
        fixes[idx['present']] = 1 if s else 0
        if s is None:
            continue
        fixes[idx['start']] = s.start
        fixes[idx['duration']] = s.duration
        if 'provider' in idx and s.provider is not None:
            fixes[idx['provider']] = inst.sched.providers[s.provider].index
        for pid, a in idx['attend'].items():
            fixes[a] = 1 if pid in s.attendees else 0
    return fixes


def evaluate_week(inst: Instance, patient: str, sessions, seconds: float = 10.0):
    """(cost, billable literal per day) of this patient's week with ``sessions`` fixed, or (inf, ()) if infeasible."""
    wm = week_model(inst, patient)
    m = cp_model.CpModel()
    m.Proto().copy_from(wm.proto)
    for i, v in _fixes(inst, wm, sessions).items():
        dom = m.Proto().variables[i].domain
        dom.clear()
        dom.extend([v, v])
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = seconds
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return float('inf'), ()
    lits = wm.built.billable_literals
    billable = tuple(int(solver.Value(lits[(patient, d)])) if (patient, d) in lits else 0 for d in wm.days)
    return solver.ObjectiveValue(), billable


def make_column(inst: Instance, patient: str, sessions, source: str, value=None) -> Column | None:
    sessions = tuple(sorted(sessions, key=lambda s: (inst.cands[s.cand_id].day, s.start, s.cand_id)))
    cache = inst._sub_cache.setdefault('_week_eval', {})
    sig = (patient, tuple(sorted((s.cand_id, s.start, s.duration, s.provider, s.attendees) for s in sessions)))
    if value is None:
        value = cache.get(sig)
    if value is None:
        value = evaluate_week(inst, patient, sessions)
        cache[sig] = value
    cost, billable = value
    if cost == float('inf'):
        return None
    sched = inst.sched
    occ: set[tuple[int, int]] = set()
    equip: Counter = Counter()
    seats: list[str] = []
    delivered: Counter = Counter()
    load: Counter = Counter()
    used_days = set()
    for s in sessions:
        c = inst.cands[s.cand_id]
        if not c.is_unlinked:
            used_days.add(c.day)
        if c.is_group:
            seats.append(c.group_id)
            continue
        if s.provider is not None:
            delivered[(sched.providers[s.provider].index, c.day)] += 1
        staff = sorted(set(s.attendees) | ({s.provider} if s.provider else set()))
        lo = s.start - c.provider_gap_buffer_before_steps
        hi = s.start + s.duration + c.provider_gap_buffer_after_steps
        for pid in staff:
            pidx = sched.providers[pid].index
            load[pidx] += 1
            for t in range(lo, hi):
                occ.add((pidx, t))
        for name in inst.resource_by_code.get(raw_treatment_code(c) or '', ()):
            for t in range(s.start, s.start + s.duration):
                equip[(name, t)] += 1
    return Column(
        patient=patient,
        sessions=sessions,
        cost=cost,
        billable_days=sum(billable),
        used_days=len(used_days),
        occupancy=frozenset(occ),
        equipment=tuple(sorted(equip.items())),
        seats=tuple(sorted(seats)),
        delivered=tuple(sorted(delivered.items())),
        load=tuple(sorted(load.items())),
        billable_by_day=billable,
        source=source,
    )


def patients(inst: Instance) -> list[str]:
    return sorted({pid for pid, _ in inst.by_pd})


def split_schedule(inst: Instance, sessions, source: str) -> dict[str, Column]:
    by_patient: dict[str, list[Session]] = defaultdict(list)
    for s in sessions:
        by_patient[inst.cands[s.cand_id].patient_id].append(s)
    out = {}
    for p in patients(inst):
        col = make_column(inst, p, by_patient.get(p, ()), source)
        if col is not None:
            out[p] = col
    return out
