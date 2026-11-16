# PATH on BL with weekly day caps that may be exceeded (AL-1233): runs and observations

Input: `data/bl_overcap_input.json` (Nitzan's 2 Nov dev fixture for 18-22.10, `allow_days_over_cap` on; known floors,
reference schedule and warm start removed, so every method starts from scratch). 92 patients, 350 patient-days,
capped ceiling 239. All runs on energy2, 16 cores each, 2 h.

## Results so far (score = production weighted objective, lower is better)

| Method | 1 h (best / mean) | 2 h (best / mean / worst) | Total billable | Capped |
|---|---|---|---|---|
| CP-SAT production (5 seeds) | 18,357 / 18,739 | 17,882 / 18,289 / 18,842 | 245-248 | 228-230 |
| PATH v1 from scratch (3 seeds, stopped at ~35 min) | - | - | 249-253 | 225-226 |
| PATH v3 (5 seeds) | 18,376 / 18,986 | 18,064 / 18,611 / 19,209 | 248-251 | 228-230 |
| Nitzan, dev (3 h, known floors, warm start) | | 16,655 | 254 (255 in a killed billable run) | 230 |

CP-SAT's figures include production's capped-day swap penalty (10 per day), so its pure weighted score is equal or lower.

## Observations

1. Capped billable days dominate: 100 per day, and the one place PATH's local moves were weak. From scratch PATH stalled at
   222-226 capped; CP-SAT's dedicated capped search reaches 228-230 in 6-10 min (230 proven in one seed).
2. PATH's LNS is good at the total above the cap (+2-6 days over CP-SAT at the same capped count) but slow: ~10 days in 15 min.
3. In the weighted phase, day masters gave ~75% of PATH's local gains; provider and group LNS the rest; patients/day/costly
   neighbourhoods rarely succeed. Provider-cluster week masters gave nothing and broke group seat coupling (members outside
   the region stay fixed) - disabled.
4. Whole-model CP-SAT polish from PATH's incumbent (full hint completed by a fixed solve; both floors held) gave 75-90% of
   v3's total gain, and all 20 polishes improved. A full-model solve needs >60 s just to accept the hint (presolve of 128k
   variables), so polishes shorter than ~4 min are wasteful.
5. Time to a useful weighted schedule is the main loss: v3 spent ~22 min on billable days + 15 min on the first polish,
   while CP-SAT is in its weighted phase from ~25 min.
6. OR-Tools `Check failed: heuristics.fixed_search != nullptr` kills 10-32 single-worker LNS jobs per run (not
   reproducible in isolation); the driver now expires lost jobs instead of hanging.
7. Separable billable upper bound (each patient alone): 298 - far weaker than CP-SAT's 273; 41 patients are below their own
   maximum in the 251-day schedule, mostly through shared therapists. A tighter bound needs therapist capacity.

## v4 (running)

Capped start (stall 120 s) -> billable phase alternating PATH LNS with 300 s whole-model billable searches (<= 15 min) ->
weighted: 600 s polish, then 300 s polish every 600 s, PATH masters (45%) / generation (20%) / LNS between, elites'
pathways in the pool. Separate run: billable push from v3 s2 (251/230) on 32 cores toward >255.

## v4 results (6 seeds, 16 cores, 2 h)

2 h: 18,068 / 18,120 / 18,193 / 18,340 / 18,661 / ~18,666 (mean ~18,341) vs CP-SAT 17,882-18,842 (mean 18,289);
total billable 249-252 vs CP-SAT 245-248, capped 228-230 both. 1 h: v4 mean ~18,760 vs CP-SAT 18,739.
v4 closes v3's gap (mean -270) and ties CP-SAT within noise, with 2-6 more billable days, but does not yet beat it.

Billable push from v3 s2 (251/230, 32 cores, 90 min): 254 total / 230 capped (= production's delivered 254; Nitzan's
killed 1 h step reached 255). PATH LNS added nothing above 251; the two 600 s whole-model billable searches added 3.
Then one 900 s polish: 18,122 at 254 billable.

Observations:
8. Synchronous polishes idle PATH's 15 workers for 5-15 min each (drain + solve) - about half of the weighted phase.
9. Stale elite restarts (every 300 s without gain) throw away polish gains for a worse elite; with the polish producing
   most of the gain, restarts should only pick elites at least as good as the polished incumbent.
10. Above ~251 total, billable days come only from whole-model search; neighbourhoods of 15 s single-worker LNS never
    find them.

## v5 (running, 64 cores, vs CP-SAT 64 cores)

Asynchronous whole-model CP-SAT in its own process (16 workers) running back to back alongside 47 PATH workers - no
draining. Each CP-SAT search harvests up to 12 improving solutions; all their pathways go into the pool, and after
every search every day region is re-mastered over incumbent + harvested pathways (solution-pool recombination by the
hypergraph master). The CP-SAT result is adopted when better than PATH's (moved) incumbent.

## v5 result (64 cores, 2 h) vs CP-SAT production (64 cores, 2 h)

| t | 20 min | 30 min | 40 min | 1 h | 1h20 | 1h40 | 2 h |
|---|---|---|---|---|---|---|---|
| PATH v5 | 18,613 | 18,050 | 17,946 | 17,692 | 17,613 | 17,530 | **17,460** |
| CP-SAT 64c | - | 19,111 | 18,649 | 18,424 | 18,379 | 18,258 | 18,229 |

v5 final 17,460 with 254 billable / 230 capped, verified on a fresh production model (path.breakdown: OPTIMAL,
all 952 sessions matched; terms: unfulfilled 3,360, non-billable 9,600, provider 1,440, daily goal 1,950, gaps 204,
durations 306, days over cap 600). CP-SAT 64c: 18,229 with 249 billable. Better than every CP-SAT run (16 c best 17,882).
v5 at 30 min (18,050) already beats CP-SAT 64c at 2 h.
Async whole-model searches were adopted 8 times in the second hour (-2 to -76 each); PATH workers did the rest.

## 16 Nov: v6 and v7

v6 (16 cores): capped stall 300 s, 6 async CP-SAT workers, billable phase up to 25 min, restarts only near the best.
At 1 h: 18,386-18,599 (mean 18,461) vs v5 18,269-18,543 (mean 18,423) vs CP-SAT 18,357-19,177 (mean 18,739). No gain
over v5; capped still 228-229; the longer billable phase cost time.
Polish of the 255-day schedule (64 cores, 16 min): 17,618 at 255 billable / 230 capped (best score at 255).
Dantzig-Wolfe billable bound (patient-week columns, capped >= 230, 20 s pricing): stuck at 403 after 50 iterations
(55 of 92 pricing problems unfinished each round); restricted LP 255.3 - longer pricing and stabilisation needed.

v7 changes:
- record-to-record acceptance in the weighted phase (threshold 150 above the best, shrinking linearly to 0);
- every 2nd async whole-model search rewards capped days (+200 each); a result with more capped days (and no fewer
  billable) is adopted lexicographically even at a worse weighted score;
- 'billable' ruin-and-recreate neighbourhood: the weeks of patients below their cap plus the providers they share;
- feedback-driven pathway generation: keys sampled by how often accepted moves touched them, patients below cap x4;
- shorter start (capped search <= 300 s, billable phase <= 10 min).

v6 final (2 h, 16 cores): 18,137 / 17,827 / 17,899 (mean 17,954) vs v5 17,998 vs CP-SAT 18,289; capped 228-229.
Billable push round 2 (64 workers, 2 h from 255): **256 total billable days, capped 230**; bound still 271.
Dantzig-Wolfe billable bound: no progress past 403 in 90 min - pricing too slow at 20 s; shelved.

v7 final (2 h, 16 cores): 18,127 / 17,962 / 18,329 (mean 18,139) - faster early (30 min mean 19,178 vs v5 19,808) and
capped 230 on all seeds (v5/v6 228-229), but worse at 2 h than v5 (17,998) and v6 (17,954). RRT accepted 2,000-2,700
moves per run (v5: ~200): too much churn late. Billable neighbourhood: 0 gains (dropped).
Billable push round 3 (64 workers, 2 h from 256): no gain; bound still 271.
256-day schedule polish (16 cores, 2 h): 17,253 at 256 / 230 (sent to Nitzan at 17,427).
v8 (running): v7 minus the billable neighbourhood, RRT 40 vs 0 (ablation, 3 seeds each).

## Billable-day limit: inference on the 256-day schedule (16 Nov)

- All 30 therapist-days that carry a hard daily-capacity rule (6 PT therapists T002/T004/T007/T011/T013/T037 x 5 days,
  192 individual slots in total) are full: 192 of 192 slots used.
- 181 patient-days use these therapists: 170 with one slot, 11 with two. 75 of the 256 billable days need none of them.
- Billable days per patient: 0:2, 1:4, 2:8, 3:46, 4:22, 5:2 patients.
- Reading: the capped PT therapists are the binding resource. Each second capped-PT session on a patient-day is a slot
  that could make another patient-day billable, so ~11 days of headroom at most from slot reuse (256 -> ~267), consistent
  with the proven 271 ceiling. A neighbourhood that frees "double capped-PT" patient-days is the targeted move.
- Running (16:36): CP-SAT proof attempt (32 workers, 3 h, from 256, capped >= 230) and the Dantzig-Wolfe bound with
  90 s pricing and stronger dual smoothing (16 procs, 3 h).

## Billable-day upper bound 258 (16 Nov, 18:00)

`path.billable_time_bound`: a time-aggregated relaxation of the production model. Every candidate may be chosen at its
shortest duration with one eligible therapist (all mandatory therapists for joint sessions); per therapist-day the
chosen minutes fit in the therapist's availability and the hard daily session caps hold (incl. the 30 capacity-rule
therapist-days); per patient-day minutes fit in the patient's window; weekly demand targets, per-day demand caps, group
seat maxima and per-patient weekly group caps hold exactly as production keys them; joint sessions counted per
discipline (upper bound); capped total >= 230. Dropped: exact timing, gaps, group minimum seats, buffers.
- Optimum of the relaxation: **258**, proven (OPTIMAL in < 1 min).
- Validation: the 256-day schedule fixed into the relaxation is feasible and scores 256.
- Without the group constraints the relaxation gives 341-350; group seats and weekly group caps are what bind.
So the true maximum total billable days at capped 230 is in **[256, 258]** (CP-SAT's own bound was 271, Nitzan's 273).
Independent check: the same relaxation solved by SCIP (MIP) gives 258, proven optimal; its LP relaxation gives 264.
Production code confirms every constraint the relaxation keeps is hard: demand targets (objective.py:157,
billable_presolve.py:103), per-day demand caps (scheduling.py:789), group max seats (groups.py:62), weekly group caps
keyed (patient, reut_code or group_id) (groups.py:44-58), provider availability (downtime blockers, providers.py:277),
daily session caps (providers.py:735, scheduling.py:713), capacity rules, patient no-overlap within the day window.
Reproduce: pathbl/py.sh -m path.billable_time_bound data/bl_overcap_input.json --capped-floor 230 [--mip mip|lp] [--check SCHEDULE]
Solver-free certificate (18:20): `--certificate` writes the relaxation's rows and GLOP's LP duals; `certificate_check.py`
(plain Python, exact fractions, no solver) recomputes y.b + sum max((c - yA)_j x_j) and certifies **total billable <= 264**
regardless of how the duals were produced. Next: close 264 -> 258 with checkable Chvatal-Gomory cuts over the binding rows.
Sent to Nitzan (Slack DM): the 258 note with validity references and billable_time_bound.py.
