"""Pathway generation for one patient-day with the production sub-model.

Every generated pathway is valid by construction (the production constraints of that patient-day) and is
the optimum of the patient-day's production objective under a restriction:
  fit    - therapist time used by everyone else in the incumbent is blocked (the best pathway that fits)
  relax  - a random part of that blocked time is released (pathways that need a neighbour to move)
  ban    - one therapist the incumbent uses is removed (a different therapist mix)
  drop   - one session the incumbent schedules is forced out (a different code mix)
"""

from __future__ import annotations

import dataclasses
import random
from collections import defaultdict

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.handler import build_solver_model
from path.core import Instance, Pathway, _sub_sched, make_pathway, sessions_from_values
from path.master import group_occupancy

INST: Instance | None = None


def _subtract(windows, blocked_steps):
    out = []
    for a, b in windows:
        cur = a
        for t in sorted(x for x in blocked_steps if a <= x < b):
            if t > cur:
                out.append((cur, t))
            cur = max(cur, t + 1)
        if cur < b:
            out.append((cur, b))
    return tuple(out)


def others_occupancy(inst: Instance, incumbent: dict, key: tuple[str, int]) -> set[tuple[int, int]]:
    occ: set[tuple[int, int]] = set()
    day = key[1]
    for k, p in incumbent.items():
        if k != key and k[1] == day:
            occ |= p.occupancy
    own_groups = set(incumbent[key].seats) if key in incumbent else set()
    for gid, cs in inst.group_cands.items():
        if cs[0].day != day or gid in own_groups:
            continue
        if any(gid in incumbent.get((c.patient_id, c.day), Pathway((c.patient_id, c.day), ())).seats for c in cs):
            leaders, steps = group_occupancy(inst, gid)
            occ |= {(pidx, t) for pidx in leaders for t in steps}
    return occ


def _solve_variant(inst: Instance, key, blocked, ban_provider=None, drop_cand=None, seed=0) -> Pathway | None:
    base = _sub_sched(inst, key)
    by_idx = defaultdict(set)
    for pidx, t in blocked:
        by_idx[pidx].add(t)
    providers = {}
    for pid, info in base.providers.items():
        steps = by_idx.get(info.index)
        providers[pid] = dataclasses.replace(info, availability=_subtract(info.availability, steps)) if steps else info
    cands = []
    for c in base.candidates:
        if c.id == drop_cand:
            continue
        if ban_provider and ban_provider in c.eligible_provider_ids and len(c.eligible_provider_ids) > 1 \
                and ban_provider not in c.mandatory_provider_ids:
            c = dataclasses.replace(c, eligible_provider_ids=tuple(p for p in c.eligible_provider_ids if p != ban_provider))
        cands.append(c)
    sched = dataclasses.replace(base, providers=providers, candidates=cands)
    try:
        built = build_solver_model(sched, inst.weights)
    except Exception:
        return None
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 2.0
    solver.parameters.random_seed = seed
    status = solver.Solve(built.model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    sessions = sessions_from_values(inst, built.session_vars, solver.Value, [c.id for c in cands])
    p = make_pathway(inst, key, sessions, 'gen')
    if p is None or (p.occupancy & set(blocked)):
        return None
    return p


def generate_for_key(args) -> list[Pathway]:
    key, incumbent, n_variants, seed = args
    inst = INST
    rng = random.Random(hash((key, seed)) & 0xFFFFFFFF)
    occ = others_occupancy(inst, incumbent, key)
    inc = incumbent.get(key)
    out: list[Pathway] = []
    p = _solve_variant(inst, key, occ, seed=seed)
    if p is not None:
        p.source = 'fit'
        out.append(p)
    occ_list = sorted(occ)
    used = sorted({s.provider for s in inc.sessions if s.provider}) if inc else []
    scheduled = [s.cand_id for s in inc.sessions if not inst.cands[s.cand_id].is_group] if inc else []
    for v in range(n_variants):
        kind = rng.choice(['relax', 'relax', 'ban', 'drop'])
        blocked = occ
        ban = drop = None
        if kind == 'relax' and occ_list:
            keep = rng.choice([0.0, 0.3, 0.6, 0.85])
            blocked = {o for o in occ_list if rng.random() < keep}
        elif kind == 'ban' and used:
            ban = rng.choice(used)
            blocked = {o for o in occ_list if rng.random() < 0.7}
        elif kind == 'drop' and scheduled:
            drop = rng.choice(scheduled)
            blocked = {o for o in occ_list if rng.random() < 0.7}
        p = _solve_variant(inst, key, blocked, ban, drop, seed=seed + v)
        if p is not None:
            p.source = kind
            out.append(p)
    return out
