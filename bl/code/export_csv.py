import sys, csv, json
from collections import Counter
from path.core import load_instance
from rehabilitation_allocation.rehab_cpsat.candidates import raw_treatment_code
inst = load_instance(sys.argv[1])
rows = json.load(open(sys.argv[2]))
step = getattr(inst.sched, 'time_step_minutes', None)
w = csv.writer(open(sys.argv[3], 'w', newline=''))
w.writerow(['patient', 'day_index', 'treatment_code', 'group', 'start_step', 'duration_steps', 'provider', 'attendees'])
per = Counter()
for r in sorted(rows, key=lambda r: (inst.cands[r['cand_id']].patient_id, inst.cands[r['cand_id']].day, r['start'])):
    c = inst.cands[r['cand_id']]
    w.writerow([c.patient_id, c.day, raw_treatment_code(c), c.group_id or '', r['start'], r['duration'], r.get('provider') or '', ';'.join(r.get('attendees') or [])])
    per[c.patient_id] += 1
print('sessions', len(rows), 'patients', len(per), 'step_minutes', step)
