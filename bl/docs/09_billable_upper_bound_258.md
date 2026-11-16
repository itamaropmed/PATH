# BL 18-22.10 (over-cap rule, AL-1233): total billable days <= 258 at capped 230

Status: solver-proven upper bound on a relaxation of the production model. Not yet a solver-independent certificate.
Best known schedule: 256 total / 230 capped (sent earlier). So the optimum is in [256, 258].

## Input
Your 2 Nov dev fixture for 18-22.10 (sha 49560e17..., rev d27e7f0), `allow_days_over_cap` on, known floors / warm start /
reference schedule removed. Production code: svc-algo-optimizations @ dbf902e (image bl-algo:dbf902e).

## The relaxation (billable_time_bound.py)
Built from production's SchedulingModel (`build_solver_model` inputs, not a re-implementation of the rules):
- x_c in {0,1} per candidate session (unlinked candidates excluded, as in billable_day_literals).
- Individual sessions with eligible therapists: exactly one therapist z_{c,t} if chosen; mandatory therapists all consumed.
- Per therapist-day: sum of chosen shortest durations <= available steps inside the therapist's availability windows
  that day; sessions <= daily_session_cap; sessions <= the input's hard capacity rules (the 30 PT therapist-days).
- Per patient-day: sum of chosen shortest durations <= the patient's day window (patients cannot overlap).
- Weekly demand targets (sum over the week <= demand_targets[key]) and per-day demand caps, keyed by demand_key.
- Group sessions: patients seated <= group max; per-patient weekly group cap keyed (patient, reut_code or group_id).
- Billable patient-day: sum of billable contributions >= billable_day_threshold (3). Joint sessions are credited one per
  discipline among all possible participants (>= what production can credit).
- Capped total: sum_p min(weekly cap_p, billable days_p) >= 230.
- Objective: maximise total billable patient-days.
Dropped (so the relaxation can only allow more): exact start times / no-overlap geometry, gaps and buffers, group minimum
seats, priority/must-schedule rules, preferred-day and partial-day rules, soft terms.

## Why every kept constraint is valid (hard in production @ dbf902e)
- demand targets: model/objective.py:157 and model/billable_presolve.py:103 (`sum(presents) <= demand_targets[key]`)
- per-day demand caps: model/scheduling.py:789 (`_add_demand_daily_cap`)
- group max seats: model/groups.py:62; weekly group caps keyed (patient, reut_code or group_id): model/groups.py:44-58
- therapist availability: downtime blockers in the provider no-overlap, model/providers.py:277
- daily session caps: model/providers.py:735, model/scheduling.py:713; capacity rules: hard per therapist-day
- patient window + patient no-overlap: candidates restricted to the day window, model/scheduling.py (_add_patient_no_overlap)
- billable literal: model/objective.py:292 (threshold over billable_contribution_terms, model/billable.py:48)

## Results
| Solver | Result |
|---|---|
| CP-SAT (OR-Tools, 16 workers) | 258, OPTIMAL (< 1 min) |
| SCIP (MIP, same model mirrored from the CP-SAT proto) | 258, OPTIMAL |
| LP relaxation (SCIP LP) | 264 |
| Validation: the 256 schedule fixed into the relaxation | feasible, 256 |
Without the group constraints the relaxation gives 341-350: group seats and weekly group caps are what bind.
Inference on the 256 schedule: all 30 capacity-rule PT therapist-days are full (192/192 slots); 11 patient-days use two.

## Legitimacy notes / limits
- Two independent solvers agree, but this is still a solver result, not a checkable certificate. Next: extract a
  certificate (LP duals + integer rounding / combinatorial argument over the binding group constraints).
- Validity rests on each kept constraint being hard in production (references above) and on the fixture's data.
- The joint-session credit is deliberately generous; tightening it can only lower the bound.
- A CP-SAT feasibility search for "total >= 257 at capped >= 230" on the full model is running; a proof of
  infeasibility would make 256 optimal.

## Reproduce
pathbl/py.sh -m path.billable_time_bound data/bl_overcap_input.json --capped-floor 230 [--mip mip|lp] [--check SCHEDULE.json]
(depends on two small helpers: load_instance -> production SchedulingModel, and capacity_limits -> the input's hard
per-therapist-day capacity rules.)
