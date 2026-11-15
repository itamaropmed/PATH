"""Instance diagnostics: what couples patients in this BL input."""

import sys
from collections import Counter

from path.core import load_instance
from path.master import unsupported_coupling
from rehabilitation_allocation.rehab_cpsat.model.scheduling import exceedable_day_caps

inst = load_instance(sys.argv[1])
s = inst.sched
print('patients', len({p for p, _ in inst.by_pd}), 'patient-days', len(inst.by_pd), 'candidates', len(s.candidates))
print('groups', len(inst.group_cands), 'group cands', sum(len(v) for v in inst.group_cands.values()))
print('unsupported coupling:', unsupported_coupling(inst))
print('capacity rules', Counter((str(r.enforcement), str(r.bound), str(r.counts)) for r in s.capacity_rules))
print('daily caps', sum(i.daily_session_cap is not None for i in s.providers.values()),
      'soft', sum(i.daily_session_soft_cap is not None for i in s.providers.values()))
print('max_capacity>0', sum(i.max_capacity > 0 for i in s.providers.values()))
print('rest shifts', sum(len(i.provider_shifts) for i in s.providers.values()))
print('resource caps', {k: v[0] for k, v in s.resource_caps.items()})
print('reserved leader slots', len(s.reserved_leader_slots))
print('allow_days_over_cap', s.allow_days_over_cap, 'caps', Counter(exceedable_day_caps(s).values()))
print('preferred days', len(s.preferred_days_by_patient), 'must keys', len(s.must_schedule_keys))
print('presolve_phases', s.presolve_phases, 'billable_presolve', s.billable_presolve, 'secs', s.billable_presolve_seconds)
print('patient_links', len(s.patient_links), 'exclusive', len(s.exclusive_occupants_by_patient))
print('prefer_not_with', getattr(s, 'prefer_not_with', None) and len(s.prefer_not_with))
print('therapist_daily_over_penalty', s.therapist_daily_over_penalty, 'daily_goal', s.daily_goal_penalty,
      s.daily_goal_min_categories)
starts = Counter((c.fixed_start is not None, len(c.duration_options), bool(c.group_provider_pool_ids))
                 for cs in inst.group_cands.values() for c in cs[:1])
print('group shapes (fixed_start, n_durations, pool)', starts)
per_pt = Counter(c.patient_id for c in s.candidates)
print('cands per patient: min', min(per_pt.values()), 'max', max(per_pt.values()), 'mean', sum(per_pt.values()) / len(per_pt))
