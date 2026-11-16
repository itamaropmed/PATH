"""Where the billable days are lost in a schedule: patients below their own maximum, and the therapist-days that are full."""
import sys, json
from collections import Counter, defaultdict
import path.week_bound as wb
from path.core import load_instance
from path.week import split_schedule, patients
inst = wb.INST = load_instance(sys.argv[1])
sched = inst.sched
cols = split_schedule(inst, wb.read_sessions(sys.argv[2]), 'x')
caps = wb.capacity_limits(inst)
load = Counter()
for col in cols.values():
    for (kind, *rest), a in wb.column_rows(inst, col):
        if kind == 'cap':
            load[tuple(rest)] += a
full = [(k, load[k], v) for k, v in caps.items() if load[k] >= v]
print(f'capacity-rule therapist-days: {len(caps)}; at their limit: {len(full)}')
byname = {info.index: pid for pid, info in sched.providers.items()}
per_t = Counter(byname[i] for (i, d), _, _ in full)
print('therapists with most full days:', per_t.most_common(10))
bill = {p: c.billable_days for p, c in cols.items()}
print('billable days per patient histogram:', sorted(Counter(bill.values()).items()))
capped_t = {i for (i, d) in caps}
print('capped therapists:', sorted(byname[i] for i in capped_t), 'sum of daily caps:', sum(caps.values()))
rows = json.load(open(sys.argv[2]))
from rehabilitation_allocation.rehab_cpsat.candidates import raw_treatment_code
use = defaultdict(int); disc = Counter()
for r in rows:
    c = inst.cands[r['cand_id']]
    if r.get('provider') is not None and sched.providers[r['provider']].index in capped_t and not c.is_group:
        use[(c.patient_id, c.day)] += 1
# billable patient-days from the week columns
bdays = set()
for p, col in cols.items():
    for d in getattr(col, 'billable_day_set', ()) or ():
        bdays.add((p, d))
print('capped-therapist individual sessions:', sum(use.values()))
print('patient-days with 0/1/2+ capped-therapist sessions:', Counter(min(v, 2) for v in use.values()), 'patient-days total with any:', len(use))
print('column attrs:', [a for a in dir(next(iter(cols.values()))) if not a.startswith('_')])
