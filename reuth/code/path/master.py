"""The PATH hypergraph master: choose one pathway per patient-day in a region, CP-SAT as the solver.

Hyperlinks (bounded):
  patient-day            exactly one pathway (the empty pathway is always available)
  therapist x step       at most 1  (pathways, group-leader nodes, rest-shift placement nodes)
  equipment x step       at most capacity
  weekly demand key      at most its target
  therapist weekly cap   at most max_capacity
  group instance         0 or [min, max] seats, switched on by its group node
Locks, as production's lexicographic tiers: tier fulfilment and billable days never fall below the incumbent's.
Pathways outside the region stay fixed at the incumbent.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.candidates import raw_treatment_code
from path.core import Instance, Pathway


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
):
    sched = inst.sched
    fixed = {k: p for k, p in incumbent.items() if k not in region_keys}
    region_days = {d for _, d in region_keys}

    fixed_occ: set[tuple[int, int]] = set()
    fixed_equip: Counter = group_resource_usage(inst)
    fixed_demand: Counter = Counter()
    fixed_load: Counter = Counter()
    fixed_tier: Counter = Counter()
    fixed_billable = 0
    for p in fixed.values():
        fixed_occ |= p.occupancy
        fixed_equip.update(dict(p.equipment))
        fixed_demand.update(dict(p.demand))
        fixed_load.update(dict(p.load))
        fixed_tier.update(dict(p.tier))
        fixed_billable += p.billable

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
    tier_terms: dict[int, list] = defaultdict(list)
    billable_terms: list = []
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
            for prio, w in p.tier:
                tier_terms[prio].append(w * x)
            if p.billable:
                billable_terms.append(x)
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
        leaders, steps = group_occupancy(inst, gid)
        for pidx in leaders:
            for t in steps:
                occ_terms[(pidx, t)].append(y)
        held_before = any(gid in incumbent[k].seats for k in keys)
        c = cs[0]
        if c.priority is not None and held_before:
            m.Add(y == 1)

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

    inc_tier: Counter = Counter()
    for p in incumbent.values():
        inc_tier.update(dict(p.tier))
    for prio, terms in tier_terms.items():
        m.Add(sum(terms) + fixed_tier.get(prio, 0) >= inc_tier.get(prio, 0))
    inc_billable = sum(p.billable for p in incumbent.values())
    m.Add(sum(billable_terms) + fixed_billable >= inc_billable)

    for key, xs in choice.items():
        for x, p in xs:
            m.AddHint(x, 1 if p.signature == incumbent[key].signature else 0)
    for gid, y in group_vars.items():
        keys = {(c.patient_id, c.day) for c in inst.group_cands[gid]}
        m.AddHint(y, 1 if any(gid in incumbent[k].seats for k in keys) else 0)

    m.Maximize(sum(objective))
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
