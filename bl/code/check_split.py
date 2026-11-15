"""Check that patient-week columns reproduce production's objective: sum(cost) - group constant == full objective."""

import json
import sys
import time

from path.core import Session, load_instance
from path.week import group_constant, patients, split_schedule

inp, sched_path = sys.argv[1], sys.argv[2]
t0 = time.time()
inst = load_instance(inp)
sessions = [Session(s['cand_id'], s['start'], s['duration'], s.get('provider'), tuple(s.get('attendees') or ()))
            for s in json.load(open(sched_path))]
cols = split_schedule(inst, sessions, 'check')
t1 = time.time()
total = sum(c.cost for c in cols.values())
gc = group_constant(inst)
print(f'patients {len(patients(inst))} columns {len(cols)} sum_cost {total} group_constant {gc} '
      f'-> {total - gc}  billable {sum(c.billable_days for c in cols.values())}  ({t1 - t0:.1f}s)')
empty = split_schedule(inst, [], 'empty')
print(f'empty schedule: {sum(c.cost for c in empty.values()) - gc}, columns {len(empty)}')
