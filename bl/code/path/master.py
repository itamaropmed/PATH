"""The PATH hypergraph master: choose one pathway per patient-day in a region, CP-SAT as the solver.

Hyperlinks (bounded):
  patient-day            exactly one pathway (the empty pathway is always available)
  therapist x step       at most 1  (pathways, group-leader nodes, rest-shift placement nodes)
  equipment x step       at most capacity
  weekly demand key      at most its target
  therapist weekly cap   at most max_capacity
  group instance         0 or [min, max] seats, switched on by its group node
  must-schedule key      at least one chosen pathway schedules it
  patient x group code   weekly seats <= the care plan's group frequency
  patient week           used days <= max days; partial days <= cap; a non-preferred day only with every preferred one;
                         days above a soft cap cost extra_day_penalty each
  capped billable days   per patient min(cap, billable days) totals at least production's capped floor; each capped
                         day below what the capped presolve held costs CAPPED_DAY_SWAP_PENALTY
  therapist day rule     individual sessions delivered <= its hard upper limit
Locks: each lexicographic lock production's presolve placed on the model (fulfilment tiers, billable floor, configured
tiers), at production's own bound.
Pathways outside the region stay fixed at the incumbent.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.candidates import raw_treatment_code
from rehabilitation_allocation.rehab_cpsat._policy import billable_threshold_is_usable
from rehabilitation_allocation.rehab_cpsat.model.billable_presolve import CAPPED_DAY_SWAP_PENALTY
from rehabilitation_allocation.rehab_cpsat.model.scheduling import exceedable_day_caps
from rehabilitation_allocation.rehab_cpsat.model.objective import PRIORITY_TIER_SCALE, tier_coefficient
from path.core import Instance, Pathway


@dataclass(frozen=True)
class Lock:
    """One presolve lock of production's model: the tier terms ``labels`` at ``priority`` sum to at most ``bound``."""

    priority: int | None
    labels: tuple[str, ...]
    bound: int
    billable_days: int


@dataclass(frozen=True)
class CappedBillable:
    """Production's capped billable-day presolve: each patient's cap on counted billable days, the capped total held
    as a floor, and the capped days each patient held in its first search."""

    caps: dict[str, int]
    floor: int | None
    held: dict[str, int]


def day_caps(inst: Instance) -> tuple[dict[str, int], dict[str, int]]:
    """Production's (hard, soft) weekly day caps per patient."""
    sched = inst.sched
    if sched.allow_days_over_cap:
        return {}, exceedable_day_caps(sched)
    return sched.max_days_by_patient, sched.soft_max_days_by_patient


def week_cost(inst: Instance, pathways: dict, capped: CappedBillable | None) -> int:
    """The part of production's final objective that spans a patient's week: soft day-cap overruns and capped-day
    shortfalls."""
    used, billable = Counter(), Counter()
    for (patient, _), p in pathways.items():
        used[patient] += p.used
        billable[patient] += p.billable
    _, soft = day_caps(inst)
    cost = inst.weights.extra_day_penalty * sum(max(0, used[p] - cap) for p, cap in soft.items())
    if capped is not None:
        cost += CAPPED_DAY_SWAP_PENALTY * sum(
            max(0, held - min(capped.caps.get(p, held), billable[p])) for p, held in capped.held.items()
        )
    return cost


def meets_capped_floor(capped: CappedBillable | None, pathways: dict) -> bool:
    if capped is None or capped.floor is None:
        return True
    billable = Counter()
    for (patient, _), p in pathways.items():
        billable[patient] += p.billable
    return sum(min(cap, billable[p]) for p, cap in capped.caps.items()) >= capped.floor


def lock_constant(inst: Instance, lock: Lock) -> int:
    total = 0
    if 'fulfillment' in lock.labels:
        for key, (priority, coefficient) in inst.tier_keys.items():
            if priority == lock.priority:
                total += coefficient * inst.sched.demand_targets.get(key, inst.demand_sizes[key])
        total += sum(lock_group_coefficient(inst, lock, gid) for gid in inst.group_cands) * -1
    if 'billable_days' in lock.labels:
        total += PRIORITY_TIER_SCALE * lock.billable_days
    return total


def lock_coefficient(lock: Lock, p: Pathway) -> int:
    coefficient = 0
    if 'fulfillment' in lock.labels:
        coefficient -= dict(p.tier).get(lock.priority, 0)
    if 'billable_days' in lock.labels:
        coefficient -= PRIORITY_TIER_SCALE * p.billable
    if 'optional_attendance' in lock.labels:
        coefficient += PRIORITY_TIER_SCALE * p.optional_absent
    return coefficient


def lock_group_coefficient(inst: Instance, lock: Lock, gid: str) -> int:
    """Coefficient of the group's held literal: a prioritised group's tier term is its weight while not held."""
    first = inst.group_cands[gid][0]
    if 'fulfillment' not in lock.labels or first.priority != lock.priority:
        return 0
    return -tier_coefficient(first.priority_multiplier)


def lock_value(inst: Instance, lock: Lock, pathways: dict) -> int:
    held = {g for p in pathways.values() for g in p.seats}
    return (
        lock_constant(inst, lock)
        + sum(lock_coefficient(lock, p) for p in pathways.values())
        + sum(lock_group_coefficient(inst, lock, gid) for gid in held)
    )


def group_occupancy(inst: Instance, gid: str) -> tuple[list[int], list[int]]:
    """(leader provider indices, steps) the group instance occupies while it runs."""
    c = inst.group_cands[gid][0]
    dur = max(c.duration_options)
    start = c.fixed_start if c.fixed_start is not None else c.window_start
    lo = start - c.provider_gap_buffer_before_steps
    hi = start + dur + c.provider_gap_buffer_after_steps
    leaders = [inst.sched.providers[p].index for p in c.mandatory_provider_ids if p in inst.sched.providers]
    return leaders, list(range(lo, hi))


def group_resource_usage(inst: Instance) -> Counter:
    """Production charges every group instance's whole window to its resource, held or not."""
    use: Counter = Counter()
    for gid, cs in inst.group_cands.items():
        c = cs[0]
        for name in inst.resource_by_code.get(raw_treatment_code(c) or '', ()):
            for t in range(c.window_start, c.window_end):
                use[(name, t)] += 1
    return use


def solve_master(
    inst: Instance,
    incumbent: dict[tuple[str, int], Pathway],
    pool: dict[tuple[str, int], list[Pathway]],
    region_keys: set[tuple[str, int]],
    seconds: float,
    workers: int,
    seed: int = 0,
    log=None,
    noise: float = 0.0,
    locks: tuple[Lock, ...] = (),
    capped: CappedBillable | None = None,
):
    sched = inst.sched
    fixed = {k: p for k, p in incumbent.items() if k not in region_keys}
    region_days = {d for _, d in region_keys}

    fixed_occ: set[tuple[int, int]] = set()
    fixed_equip: Counter = group_resource_usage(inst)
    fixed_demand: Counter = Counter()
    fixed_load: Counter = Counter()
    for p in fixed.values():
        fixed_occ |= p.occupancy
        fixed_equip.update(dict(p.equipment))
        fixed_demand.update(dict(p.demand))
        fixed_load.update(dict(p.load))

    # fixed groups (outside the region) that are held keep their leaders busy
    for gid, cs in inst.group_cands.items():
        keys = {(c.patient_id, c.day) for c in cs}
        if keys <= region_keys:
            continue
        if any(gid in fixed.get((c.patient_id, c.day), Pathway((c.patient_id, c.day), ())).seats for c in cs):
            leaders, steps = group_occupancy(inst, gid)
            for pidx in leaders:
                for t in steps:
                    fixed_occ.add((pidx, t))

    m = cp_model.CpModel()
    choice: dict[tuple[str, int], list[tuple[cp_model.IntVar, Pathway]]] = {}
    occ_terms: dict[tuple[int, int], list] = defaultdict(list)
    equip_terms: dict[tuple[str, int], list] = defaultdict(list)
    demand_terms: dict[tuple, list] = defaultdict(list)
    load_terms: dict[int, list] = defaultdict(list)
    seat_terms: dict[str, list] = defaultdict(list)
    objective = []
    noise_rng = random.Random(seed) if noise else None
    n_vars = 0
    for key in sorted(region_keys):
        options = {}
        for p in [incumbent[key], *pool.get(key, [])]:
            if p.signature in options:
                continue
            if p.occupancy & fixed_occ:
                continue
            options[p.signature] = p
        xs = []
        for i, p in enumerate(options.values()):
            x = m.NewBoolVar(f'x_{key[0]}_{key[1]}_{i}')
            xs.append((x, p))
            for o in p.occupancy:
                occ_terms[o].append(x)
            for r, u in p.equipment:
                equip_terms[r].append(u * x)
            for k, u in p.demand:
                demand_terms[k].append(u * x)
            for idx, u in p.load:
                load_terms[idx].append(u * x)
            for g in p.seats:
                seat_terms[g].append(x)
            value = p.z * (1 + noise * noise_rng.gauss(0, 1)) if noise_rng else p.z
            objective.append(int(round(value)) * x)
        n_vars += len(xs)
        m.AddExactlyOne([x for x, _ in xs])
        choice[key] = xs

    # group nodes for groups whose seats are all inside the region
    group_vars = {}
    for gid, cs in inst.group_cands.items():
        keys = {(c.patient_id, c.day) for c in cs}
        if not keys <= region_keys:
            continue
        y = m.NewBoolVar(f'y_{gid}')
        group_vars[gid] = y
        seats = seat_terms.get(gid, [])
        for x in seats:
            m.AddImplication(x, y)
        m.Add(sum(seats) >= y)
        mn, mx = sched.group_caps.get(gid, (0, len(cs)))
        m.Add(sum(seats) >= mn * y)
        m.Add(sum(seats) <= mx * y)
        if gid in sched.required_group_ids:
            m.Add(y == 1)
        leaders, steps = group_occupancy(inst, gid)
        for pidx in leaders:
            for t in steps:
                occ_terms[(pidx, t)].append(y)

    # rest shifts on region days
    n_shift = 0
    spd = sched.time_grid.steps_per_day
    for pid, info in sched.providers.items():
        for e, l, d in info.provider_shifts:
            if d <= 0 or l - e < d or e // spd not in region_days:
                continue
            qs = []
            for t0 in range(e, l - d + 1):
                if any((info.index, t) in fixed_occ for t in range(t0, t0 + d)):
                    continue
                q = m.NewBoolVar(f'q_{info.index}_{t0}')
                qs.append(q)
                for t in range(t0, t0 + d):
                    occ_terms[(info.index, t)].append(q)
            if not qs:
                return None, {'status': 'NO_SHIFT_PLACEMENT'}
            m.AddExactlyOne(qs)
            n_shift += 1

    for o, terms in occ_terms.items():
        if len(terms) > 1 or o in fixed_occ:
            m.Add(sum(terms) <= (0 if o in fixed_occ else 1))
    for (name, t), terms in equip_terms.items():
        cap = sched.resource_caps[name][0]
        m.Add(sum(terms) <= cap - fixed_equip.get((name, t), 0))
    for k, terms in demand_terms.items():
        m.Add(sum(terms) <= sched.demand_targets.get(k, 10**6) - fixed_demand.get(k, 0))
    for idx, terms in load_terms.items():
        info = sched.providers[inst.provider_by_index[idx]]
        if info.max_capacity > 0:
            m.Add(sum(terms) <= info.max_capacity - fixed_load.get(idx, 0))

    costs = _add_week_rules(m, inst, fixed, choice, capped)
    fixed_held = {g for p in fixed.values() for g in p.seats}
    for lock in locks:
        expr = lock_constant(inst, lock) + sum(lock_coefficient(lock, p) for p in fixed.values())
        expr += sum(lock_coefficient(lock, p) * x for xs in choice.values() for x, p in xs if lock_coefficient(lock, p))
        for gid in inst.group_cands:
            w = lock_group_coefficient(inst, lock, gid)
            if w:
                expr += w * (group_vars[gid] if gid in group_vars else int(gid in fixed_held))
        m.Add(expr <= lock.bound)


    for key, xs in choice.items():
        for x, p in xs:
            m.AddHint(x, 1 if p.signature == incumbent[key].signature else 0)
    for gid, y in group_vars.items():
        keys = {(c.patient_id, c.day) for c in inst.group_cands[gid]}
        m.AddHint(y, 1 if any(gid in incumbent[k].seats for k in keys) else 0)

    m.Maximize(sum(objective) - sum(costs))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = workers
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.random_seed = seed
    solver.parameters.linearization_level = 2
    status = solver.Solve(m)
    info = {'status': solver.StatusName(status), 'vars': n_vars, 'shifts': n_shift,
            'groups': len(group_vars), 'wall': solver.WallTime()}
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, info
    chosen = {}
    for key, xs in choice.items():
        for x, p in xs:
            if solver.Value(x):
                chosen[key] = p
                break
    info['objective'] = solver.ObjectiveValue()
    info['bound'] = solver.BestObjectiveBound()
    return chosen, info


def _add_week_rules(m: cp_model.CpModel, inst: Instance, fixed: dict, choice: dict, capped) -> list:
    """Production's rules that span patient-days, over the chosen pathways (region) plus the fixed incumbent; returns
    the week's cost terms for the objective."""
    sched = inst.sched

    def total(attr_of):
        expr = [attr_of(p) * x for xs in choice.values() for x, p in xs if attr_of(p)]
        return sum(expr) + sum(attr_of(p) for p in fixed.values())

    for key in sched.must_schedule_keys:
        m.Add(total(lambda p: key in p.must) >= 1)

    for code_key, cap in (sched.group_weekly_caps or {}).items():
        m.Add(total(lambda p: p.group_codes.count(code_key)) <= cap)

    for rule in sched.capacity_rules:
        if rule.provider_id not in sched.providers:
            continue
        day = (rule.day - sched.time_reference.date()).days
        pidx = sched.providers[rule.provider_id].index
        m.Add(total(lambda p: p.key[1] == day and dict(p.delivered).get(pidx, 0)) <= rule.limit)

    used = {k: sum(x for x, p in xs if p.used) for k, xs in choice.items()}
    used.update({k: int(p.used) for k, p in fixed.items()})
    hard, soft = day_caps(inst)
    costs = []
    for patient, cap in hard.items():
        days = [u for (pid, _), u in used.items() if pid == patient]
        if len(days) > cap:
            m.Add(sum(days) <= cap)
    for patient, cap in soft.items():
        days = [u for (pid, _), u in used.items() if pid == patient]
        if len(days) > cap:
            over = m.NewIntVar(0, len(days) - cap, f'over_{patient}')
            m.Add(over >= sum(days) - cap)
            costs.append(inst.weights.extra_day_penalty * over)
    for (patient, day), u in used.items():
        preferred = sched.preferred_days_by_patient.get(patient)
        if preferred and day not in preferred:
            for pref in preferred:
                if (patient, pref) in used and not all(c.is_unlinked for c in inst.by_pd[(patient, pref)]):
                    m.Add(u <= used[(patient, pref)])

    if sched.max_days_below_billable_threshold is not None and billable_threshold_is_usable(sched.billable_day_threshold):
        for patient in {pid for pid, _ in used}:
            m.Add(total(lambda p: p.key[0] == patient and p.partial) <= sched.max_days_below_billable_threshold)

    if capped is not None:
        counted = {}
        for patient, cap in capped.caps.items():
            counted[patient] = m.NewIntVar(0, cap, f'capped_{patient}')
            m.Add(counted[patient] <= total(lambda p: p.key[0] == patient and p.billable))
        if capped.floor is not None:
            m.Add(sum(counted.values()) >= capped.floor)
        for patient, held in capped.held.items():
            shortfall = m.NewIntVar(0, held, f'capped_shortfall_{patient}')
            m.Add(shortfall >= held - counted[patient])
            costs.append(CAPPED_DAY_SWAP_PENALTY * shortfall)
    return costs


def unsupported_coupling(inst: Instance) -> str | None:
    """A production rule spanning patient-days that the master does not model, or None."""
    sched = inst.sched
    groups = [cs[0] for cs in inst.group_cands.values()]
    if any(c.fixed_start is None or len(c.duration_options) > 1 or c.group_provider_pool_ids for c in groups):
        return 'groups with a flexible start, duration or leader'
    if any(getattr(c, 'group_optional_provider_ids', ()) for c in sched.candidates):
        return 'group optional providers'
    if any(patients or providers for patients, providers in (sched.exclusive_occupants_by_patient or {}).values()):
        return 'group exclusive occupants'
    if any(r.enforcement != 'hard' or r.bound != 'upper' or r.counts != 'individual' for r in sched.capacity_rules):
        return 'capacity rules other than hard upper limits on individual sessions'
    if any(i.daily_session_cap is not None or i.daily_session_soft_cap is not None for i in sched.providers.values()):
        return 'daily session caps'
    return None
