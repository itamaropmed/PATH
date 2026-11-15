"""Exact, fast check of the rows that couple patients, for a schedule given as patient-week columns.

Production's model of a whole week = each patient's week model (enforced inside each column) + these rows:
  therapist time    each (therapist, step) used by at most one session, group leader or reserved slot
  equipment         per (resource, step) at most capacity minus the windows production always charges to groups
  therapist load    sessions staffed per therapist <= max_capacity
  capacity rules    individual sessions a therapist delivers on a day <= the input's hard limit
  group instances   a group runs iff it has a seat; seats within [min, max]; required groups run
plus the lexicographic floors (billable days, priority-tier fulfilment). The objective is sum(cost) - group constant.
"""

from __future__ import annotations

from collections import Counter

from path.master import group_occupancy, group_resource_usage
from path.week_bound import capacity_limits


class Coupling:
    def __init__(self, inst):
        self.inst = inst
        sched = inst.sched
        self.fixed_eq = group_resource_usage(inst)
        self.eq_cap = {name: cap for name, (cap, _codes) in sched.resource_caps.items()}
        self.load_cap = {info.index: info.max_capacity for info in sched.providers.values() if info.max_capacity > 0}
        self.day_cap = capacity_limits(inst)
        self.group_occ = {gid: group_occupancy(inst, gid) for gid in inst.group_cands}
        self.group_caps = {gid: sched.group_caps.get(gid, (0, len(cs))) for gid, cs in inst.group_cands.items()}
        self.required = set(sched.required_group_ids)

    def violations(self, columns) -> list[str]:
        occ: Counter = Counter()
        eq: Counter = Counter(self.fixed_eq)
        load: Counter = Counter()
        day: Counter = Counter()
        seats: Counter = Counter()
        for col in columns:
            occ.update(col.occupancy)
            for key, u in col.equipment:
                eq[key] += u
            for i, u in col.load:
                load[i] += u
            for key, u in col.delivered:
                day[key] += u
            seats.update(col.seats)
        bad = []
        for gid, (mn, mx) in self.group_caps.items():
            n = seats.get(gid, 0)
            if n == 0:
                if gid in self.required:
                    bad.append(f'required group {gid} not held')
                continue
            if not mn <= n <= mx:
                bad.append(f'group {gid} seats {n} not in [{mn}, {mx}]')
            leaders, steps = self.group_occ[gid]
            for i in leaders:
                for t in steps:
                    occ[(i, t)] += 1
        bad += [f'therapist {k} double-booked' for k, n in occ.items() if n > 1]
        bad += [f'equipment {k} over capacity' for k, n in eq.items() if n > self.eq_cap.get(k[0], 10 ** 9)]
        bad += [f'therapist {i} load {n}' for i, n in load.items() if n > self.load_cap.get(i, 10 ** 9)]
        bad += [f'therapist-day {k} delivers {n}' for k, n in day.items() if n > self.day_cap.get(k, 10 ** 9)]
        return bad
