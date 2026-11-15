"""PATH for Reuth: instance, pathways and exact pathway values from the production model.

A pathway is one patient-day: the values of every candidate session of that patient on that day
(present, start, duration, delivery provider, attending joint staff, required and optional). Its value Z(p) is computed by the
production CP-SAT objective on a sub-model holding only that patient-day, so it matches production
exactly: production objective of a full schedule = const - sum of Z over its patient-days.
"""

from __future__ import annotations

import dataclasses
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from models.rehab.algo_input import RehabilitationInput
from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.candidates import (
    CandidateSession,
    SchedulingModel,
    build_scheduling_model,
    raw_treatment_code,
)
from rehabilitation_allocation.rehab_cpsat.handler import build_solver_model
from rehabilitation_allocation.rehab_cpsat.model.billable import billable_contribution_terms
from rehabilitation_allocation.rehab_cpsat.model.objective import ObjectiveWeights, tier_coefficient


@dataclass(frozen=True)
class Session:
    cand_id: str
    start: int
    duration: int
    provider: str | None
    attendees: tuple[str, ...] = ()


@dataclass
class Pathway:
    key: tuple[str, int]
    sessions: tuple[Session, ...]
    z: float = 0.0
    billable: int = 0
    occupancy: frozenset[tuple[int, int]] = frozenset()
    equipment: tuple[tuple[str, int], ...] = ()
    demand: tuple[tuple[tuple[str, ...], int], ...] = ()
    load: tuple[tuple[int, int], ...] = ()
    seats: tuple[str, ...] = ()
    tier: tuple[tuple[int, int], ...] = ()
    delivered: tuple[tuple[int, int], ...] = ()
    must: tuple[tuple[str, ...], ...] = ()
    group_codes: tuple[tuple[str, str], ...] = ()
    used: bool = False
    partial: bool = False
    optional_absent: int = 0
    source: str = ''

    @property
    def signature(self) -> tuple:
        return (self.key, tuple(sorted(self.sessions, key=lambda s: s.cand_id)))


@dataclass
class Instance:
    rehab_input: RehabilitationInput
    sched: SchedulingModel
    cands: dict[str, CandidateSession]
    by_pd: dict[tuple[str, int], list[CandidateSession]]
    provider_by_index: dict[int, str]
    resource_by_code: dict[str, list[str]]
    group_cands: dict[str, list[CandidateSession]]
    tier_keys: dict[tuple[str, ...], tuple[int, int]]
    demand_sizes: Counter
    weights: ObjectiveWeights
    _sub_cache: dict = field(default_factory=dict)

    @property
    def patient_days(self) -> list[tuple[str, int]]:
        return sorted(self.by_pd)


def attendance(sv) -> dict:
    """Every joint attendee bool of a session, required and optional, by provider id."""
    return {**sv.required_attendance, **sv.optional_attendance}


def load_instance(path: str) -> Instance:
    rehab_input = RehabilitationInput.model_validate(json.load(open(path)))
    sched = build_scheduling_model(rehab_input)
    cands = {c.id: c for c in sched.candidates}
    by_pd: dict[tuple[str, int], list[CandidateSession]] = defaultdict(list)
    group_cands: dict[str, list[CandidateSession]] = defaultdict(list)
    for c in sched.candidates:
        by_pd[(c.patient_id, c.day)].append(c)
        if c.is_group and c.group_id is not None:
            group_cands[c.group_id].append(c)
    tier_keys: dict[tuple[str, ...], tuple[int, int]] = {}
    for c in sched.candidates:
        if not c.is_group and c.priority is not None and c.demand_key not in tier_keys:
            tier_keys[c.demand_key] = (c.priority, tier_coefficient(c.priority_multiplier))
    resource_by_code: dict[str, list[str]] = defaultdict(list)
    for name, (_cap, codes) in sched.resource_caps.items():
        for code in codes:
            resource_by_code[code].append(name)
    return Instance(
        rehab_input=rehab_input,
        sched=sched,
        cands=cands,
        by_pd=dict(by_pd),
        provider_by_index={info.index: pid for pid, info in sched.providers.items()},
        resource_by_code=dict(resource_by_code),
        group_cands=dict(group_cands),
        tier_keys=tier_keys,
        demand_sizes=Counter(c.demand_key for c in sched.candidates if not c.is_group),
        weights=ObjectiveWeights.from_input(rehab_input),
    )


# ---------------------------------------------------------------- patient-day sub-model

@dataclass
class SubModel:
    key: tuple[str, int]
    built: object
    proto: object
    empty_value: float
    var_index: dict[str, dict[str, int]]
    attend_index: dict[str, dict[str, int]]
    contribution: object
    optional_slots: frozenset[tuple[str, str]]


def _sub_sched(inst: Instance, key: tuple[str, int]) -> SchedulingModel:
    sched = inst.sched
    sub_cands = inst.by_pd[key]
    providers = {pid: dataclasses.replace(info, provider_shifts=()) for pid, info in sched.providers.items()}
    sub_groups = {c.group_id for c in sub_cands if c.is_group}
    group_caps = {g: (min(1, mx), mx) for g, (_mn, mx) in sched.group_caps.items() if g in sub_groups}
    return dataclasses.replace(
        sched,
        candidates=list(sub_cands),
        providers=providers,
        group_caps=group_caps,
        required_group_ids=frozenset(),
        must_schedule_keys=frozenset(),
        max_days_by_patient={},
        soft_max_days_by_patient={},
        allow_days_over_cap=False,
        capped_billable_days_floor=None,
        billable_days_floor=None,
        presolve_phases=None,
        warm_start_schedule=None,
        billable_presolve=False,
    )


def sub_model(inst: Instance, key: tuple[str, int]) -> SubModel:
    if key in inst._sub_cache:
        return inst._sub_cache[key]
    built = build_solver_model(_sub_sched(inst, key), inst.weights)
    var_index: dict[str, dict[str, int]] = {}
    attend_index: dict[str, dict[str, int]] = {}
    for cid, sv in built.session_vars.items():
        idx = {'present': sv.present.Index(), 'start': sv.start.Index(), 'duration': sv.duration.Index()}
        if sv.provider is not None:
            idx['provider'] = sv.provider.Index()
        var_index[cid] = idx
        attend_index[cid] = {pid: a.Index() for pid, a in attendance(sv).items()}
    contribution = sum(
        term
        for sv in built.session_vars.values()
        if not sv.candidate.is_unlinked
        for term in billable_contribution_terms(built.model, built.sched, sv)
    )
    optional_slots = frozenset((cid, pid) for cid, sv in built.session_vars.items() for pid in sv.optional_attendance)
    proto = built.model.Proto()
    sm = SubModel(key, built, proto, 0.0, var_index, attend_index, contribution, optional_slots)
    sm.empty_value = evaluate(inst, sm, ())[0]
    inst._sub_cache[key] = sm
    return sm


def _solver(workers: int = 1, seconds: float = 10.0, seed: int = 0) -> cp_model.CpSolver:
    s = cp_model.CpSolver()
    s.parameters.num_search_workers = workers
    s.parameters.max_time_in_seconds = seconds
    s.parameters.random_seed = seed
    return s


def _fixed_copy(sm: SubModel, fixes: dict[int, int]) -> cp_model.CpModel:
    m = cp_model.CpModel()
    m.Proto().copy_from(sm.proto)
    for idx, val in fixes.items():
        dom = m.Proto().variables[idx].domain
        dom.clear()
        dom.extend([val, val])
    return m


def _fixes(inst: Instance, sm: SubModel, sessions: tuple[Session, ...]) -> dict[int, int]:
    fixes: dict[int, int] = {}
    chosen = {s.cand_id: s for s in sessions}
    for cid, idx in sm.var_index.items():
        s = chosen.get(cid)
        fixes[idx['present']] = 1 if s else 0
        if s is None:
            continue
        fixes[idx['start']] = s.start
        fixes[idx['duration']] = s.duration
        if 'provider' in idx and s.provider is not None:
            fixes[idx['provider']] = inst.sched.providers[s.provider].index
        for pid, a in sm.attend_index[cid].items():
            fixes[a] = 1 if pid in s.attendees else 0
    return fixes


def evaluate(inst: Instance, sm: SubModel, sessions: tuple[Session, ...]) -> tuple[float, int, int]:
    """Production objective of the sub-model with this patient-day fixed, its billable literal and its billable
    contribution (the count production's partial-day cap compares with the threshold)."""
    m = _fixed_copy(sm, _fixes(inst, sm, sessions))
    solver = _solver()
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return float('inf'), 0, 0
    lit = sm.built.billable_literals.get(sm.key)
    billable = int(solver.Value(lit)) if lit is not None else 0
    return solver.ObjectiveValue(), billable, int(solver.Value(sm.contribution))


# ---------------------------------------------------------------- pathway construction

def make_pathway(inst: Instance, key: tuple[str, int], sessions: tuple[Session, ...], source: str,
                 value: tuple[float, int, int] | None = None) -> Pathway | None:
    sm = sub_model(inst, key)
    sig = (key, tuple(sorted(sessions, key=lambda s: s.cand_id)))
    cache = inst._sub_cache.setdefault('_eval', {})
    if value is None:
        value = cache.get(sig)
    if value is None:
        value = evaluate(inst, sm, sessions)
        cache[sig] = value
    obj, billable, contribution = value
    if obj == float('inf'):
        return None
    used = any(not inst.cands[s.cand_id].is_unlinked for s in sessions)
    sched = inst.sched
    delivered: Counter = Counter()
    must: set[tuple[str, ...]] = set()
    group_codes: list[tuple[str, str]] = []
    occ: set[tuple[int, int]] = set()
    equip: Counter = Counter()
    demand: Counter = Counter()
    load: Counter = Counter()
    tier: Counter = Counter()
    seats: list[str] = []
    for s in sessions:
        c = inst.cands[s.cand_id]
        if c.is_group:
            seats.append(c.group_id)
            if not c.is_unlinked:
                group_codes.append((c.patient_id, c.reut_code or c.group_id))
            continue
        demand[c.demand_key] += 1
        if s.provider is not None:
            delivered[sched.providers[s.provider].index] += 1
        if c.reut_code is not None:
            must.update(k for k in (c.demand_key, c.demand_key[:2]) if k in sched.must_schedule_keys)
        if c.demand_key in inst.tier_keys:
            priority, coefficient = inst.tier_keys[c.demand_key]
            tier[priority] += coefficient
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
    return Pathway(
        key=key,
        sessions=tuple(sorted(sessions, key=lambda s: (s.start, s.cand_id))),
        z=sm.empty_value - obj,
        billable=billable,
        occupancy=frozenset(occ),
        equipment=tuple(sorted(equip.items())),
        demand=tuple(sorted(demand.items())),
        load=tuple(sorted(load.items())),
        seats=tuple(sorted(seats)),
        tier=tuple(sorted(tier.items())),
        delivered=tuple(sorted(delivered.items())),
        must=tuple(sorted(must)),
        group_codes=tuple(sorted(group_codes)),
        used=used,
        partial=used and contribution < (sched.billable_day_threshold or 0),
        optional_absent=len(sm.optional_slots) - sum(
            (s.cand_id, pid) in sm.optional_slots for s in sessions for pid in s.attendees
        ),
        source=source,
    )


def sessions_from_values(inst: Instance, session_vars: dict, value, cand_ids) -> tuple[Session, ...]:
    """Read one patient-day's sessions from a solved model (``value`` is solver.Value or callback.Value)."""
    out = []
    for cid in cand_ids:
        sv = session_vars[cid]
        if not value(sv.present):
            continue
        provider = inst.provider_by_index[value(sv.provider)] if sv.provider is not None else None
        attendees = tuple(sorted(pid for pid, a in attendance(sv).items() if value(a)))
        out.append(Session(cid, value(sv.start), value(sv.duration), provider, attendees))
    return tuple(out)


def split_solution(inst: Instance, session_vars: dict, value, source: str) -> dict[tuple[str, int], Pathway]:
    out = {}
    for key, cs in inst.by_pd.items():
        sessions = sessions_from_values(inst, session_vars, value, [c.id for c in cs])
        p = make_pathway(inst, key, sessions, source)
        if p is not None:
            out[key] = p
    return out
