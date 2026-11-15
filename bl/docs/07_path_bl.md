# PATH for Beit Loewenstein (started 15 Nov 2026)

Code: `~/studies/bl/pathbl/path/` (energy2; copied to energy1). Built on Nitzan's `exp/path-study-bl` `path/`
(core, prod, master, export); new modules below. Runs in the image `bl-algo:dbf902e` (production main dbf902e)
via `pathbl/py.sh [--cpus N] -m path.<module> ...`.

## Model

**Patient-week columns** (`week.py`). One column = one patient's whole week. Its cost is production's own weighted
objective of the model built on that patient's candidates alone (`week_sched`: rest shifts, capacity rules,
cross-patient floors and presolve removed; group caps (min(1, max), max)). Every per-patient rule of production
(weekly frequency caps, 3-day cap, preferred days first, non-preferred day >= 3 billable, partial-day cap, weekly
group caps, gaps, lunch, daily goal, provider policy, reserved leader slots) holds inside the column.

**Exact decomposition.** Production's weighted objective = sum over patients of column cost - group constant
(17,360 on Oct 19: the seat coefficients production writes off as unseatable). Checked: Nitzan's best schedule
splits into 81 columns summing to exactly 19,310 (`check_split.py`).

**Coupling rows** (`coupling.py`, also the rows of `week_bound.MasterLP`): therapist x step <= 1 (sessions with
buffers, group leaders of held groups), gym <= 15 minus group windows, therapist weekly load <= max_capacity, the
30 hard per-therapist-day capacity rules, group seats in [min, max] when held, required groups held.
Lexicographic floors: billable days (and priority tiers, none in this input).

## Search (`lns.py`, `lns_async.py`)

Large-neighbourhood search on production's full model: free a set of patient-days, fix every other candidate at
the incumbent, keep the floors, hint the incumbent, CP-SAT (1 thread, 15 s). Neighbourhoods: random patients,
a therapist's patient-days, one day, a group instance with its leader's day, the costliest patients; chosen by
past success, sizes grown or shrunk by the success rate.

`lns_async.py`: every worker always works on the latest incumbent; a result's freed patient-days are grafted onto
the current incumbent, the touched weeks re-scored exactly (`week.make_column`), the coupling rows checked, and the
graft kept if it improves. Full-model re-check of the incumbent every minute.

Phases in production's order: (1) maximise billable days (until 15 min or 2 min without gain), (2) production's
weighted objective with billable days held.

## Bounds (`week_bound.py`, `lagrange.py`)

Column generation over the patient-week master (LP) stalls at the incumbent (degenerate). Lagrangian relaxation of
all coupling rows with exact patient-week pricing (CP-SAT on production's patient-week model) and subgradient
steps: valid for every multiplier vector. First runs: ~13,700 after 20 iterations (CP-SAT's own root bound: 17,092).

## Results so far (Oct 19 instance)

| Run | Cores | Billable | Objective | When |
|---|---|---|---|---|
| Production CP-SAT, 5 seeds | 16 | 217-221 | 20,231-20,639 | 2 h |
| Production CP-SAT | 64 | 220 | 22,432 / 21,082 / 20,255 | 15 min / 30 min / 2 h |
| Nitzan PATH, 8 seeds | 16 | 218-224 | 19,310-19,559 | 2 h |
| PATH-BL LNS from Nitzan's best | 64 | 224 | 19,114 | 20 min |
| PATH-BL LNS (rounds) from scratch | 64 | 223 | 20,716 / 20,161 | 15 / 25 min |
| PATH-BL async from scratch | 64 | 224 (at 6 min) | 21,379 / 20,861 | 10 / 11 min |
