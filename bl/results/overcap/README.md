# BL 18-22.10 with the over-cap rule (AL-1233): results

Input: Nitzan's 2 Nov dev fixture (sha 49560e17..., rev d27e7f0), `allow_days_over_cap` on, known floors / warm start /
reference schedule removed. Score = production weighted objective (lower is better). energy2 unless noted.
Each run folder holds `result.json` (final objective, billable, trace of accepted moves, job statistics) and, where
verified, `breakdown.json` (the schedule re-scored on a fresh production model). No schedules or inputs are stored here.

## Score, 2 hours
| Method | Cores | Seeds | Final scores | Mean |
|---|---|---|---|---|
| CP-SAT production | 16 | 5 | 17,882-18,842 | 18,289 |
| CP-SAT production | 64 | 1 | 18,229 | |
| PATH v5 | 16 | 3 | 17,818-18,101 | 17,998 |
| PATH v6 | 16 | 3 | 17,827-18,137 | 17,954 |
| PATH v7 (RRT 150) | 16 | 3 | 17,962-18,329 | 18,139 |
| PATH v8, RRT 40 | 16 | 3 | 18,326-18,489 | 18,419 |
| PATH v8, no RRT | 16 | 3 | 17,666-18,372 | 17,993 |
| PATH v10 (tabu + local branching, RRT 40) | 16 | 1 | 17,976 | |
| PATH v5 | 64 | 2 | 17,460 / 17,685 | |

## Billable days (total, with capped days >= 230)
- Production delivered 254; Nitzan's best 255.
- 256 found: PATH v5 (254) -> whole-model CP-SAT billable search 1 h (255) -> 64 workers 2 h (256). Polished to 17,253.
- Upper bounds: CP-SAT on the full model 271; per-patient separable 298; time-aggregated relaxation
  (`code/path/billable_time_bound.py`) **258** (CP-SAT and SCIP both OPTIMAL); its LP relaxation 264, certified
  solver-free by `code/certificate_check.py` (exact fractions). Optimum in **[256, 258]**.

See `docs/08_path_overcap_notes.md` (observations per version) and `docs/09_billable_upper_bound_258.md` (the bound,
validity references to production code, limits).
