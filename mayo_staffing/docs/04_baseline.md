# 04 · Baseline: the production staff-rostering engine

**Code:** `code/svc-algo-optimizations/staff_rostering_optimization/` (main 2591c0c, 2026-12-14).

**Solver:** Hexaly 15.0.20261203, one boolean per (staff, sub-shift) pair. The production time cap
`MAX_STAFF_ROSTERING_SOLVER_TIME` defaults to 30 s, and the run stops early after `no_improve_stop_seconds` (60 here).

**Pipeline** (`scripts/run_large_complex.py`, wrapped by `tools/prod_run.py`):

1. `Gen2Input.model_validate` on the input JSON.
2. `convert_gen2_to_staff_rostering_input`, which splits each shift into sub-shifts `{shift}__{i}`, one per group
   of identical positions, with a headcount.
3. `prepare_input(..., with_merge_redundant_shifts=False)`.
4. `staff_rostering()`: build variables, missing assignments, workload and relation constraints, balance objectives,
   lexicographic objectives, then solve.
5. `build_gen2_violation_report` and `convert_staff_rostering_response_to_gen2` produce `capacity_overruns`,
   `unfilled_shift_reasons` and `compatibility_score`.

## Objectives

Hexaly gets one `minimize` or `maximize` call per objective, sorted by weight, so the objective is
lexicographic. The families are listed below; `objective_names.json` in each run gives the exact order:

- broken required relations and uncovered shifts by priority (P1 first), plus missing shifts by priority;
- flexible-rule violations, both global (`{rule}_violation`) and per person (`{rule}_{staff}_violation`): min
  weekly hours, max hours, max shifts per cycle, days off, consecutive days, fairness per type;
- pending-PTO overrule, staff assignment by priority, overtime, capacity deviation, preferences (preferred staff,
  weight 8);
- minimize providers per tag, prefer consecutive days and block continuity, and baseline deviation (unused here,
  since there is no baseline plan).

## Reproduce and score

```bash
code/py.sh tools/prod_run.py --input data/raw/ukg_poc_input_24w.json --out runs/prod/t30-s0 --time 30 --seed 0
code/py.sh tools/prod_score.py --input data/raw/ukg_poc_input_24w.json --schedule runs/prod/t30-s0/output.json
python3 tools/validate.py --input data/raw/ukg_poc_input_24w.json --schedule runs/prod/t30-s0/output.json
```

- `prod_run.py` writes `output.json` (Gen2), `result.json` (status, wall time, KPIs, the full objective vector),
  `progress.jsonl` (objective vector every 5 s) and `objective_names.json`.
- `prod_score.py` rebuilds the same model, loads a schedule as the current solution and evaluates it with
`iteration_limit=0` (the constraint-checker mode find-provider uses): it gives the production objective vector for
any schedule (production or PATH) and lists broken hard-constraint families, so both are ranked by the same
lexicographic order. Verified on `runs/prod/t30-s0`: 557 of 558 objective terms equal the solver's own values. The
exception is `preferences`, which depends on auxiliary relation-satisfaction booleans that the evaluation leaves at
their default (scorer 33264 vs solver 2104), so compare `preferences` only between scored schedules, never against a
solver's own report.

## Results (2026-12-15, energy2, 16 threads per run, three runs at a time)

The server was heavily loaded by other jobs (load about 700 on 128 cores), so wall times are pessimistic. Building
the model takes about 2 minutes before the solve starts. Every run below is feasible under the production model and
passes `validate.py`.

| Run | Solver s | Uncovered P1/P2/P3 | Missing P3 positions | Filled / 9024 | Weekly-hours violation | Min-hours shortfall | Max shifts/week violation | 12Hr-weekend fairness | Blue-weekend fairness |
|---|---|---|---|---|---|---|---|---|---|
| 30 s seed 0 | 37 | 1/22/270 | 334 | 8667 | 476.5 | 8099 | 123 | 7286 | 1091 |
| 30 s seed 1 | 44 | 1/22/267 | 330 | 8671 | 624.5 | 8036 | 133 | 6895 | 1534 |
| 30 s seed 2 | 37 | 1/22/252 | 315 | 8686 | 698.0 | 7958 | 134 | 6177 | 1393 |
| 300 s seed 0 | 309 | 1/22/226 | 289 | 8712 | 119.0 | 7461 | 89 | 7314 | 800 |
| 300 s seed 1 | 309 | 1/22/227 | 290 | 8711 | 85.5 | 7470 | 77 | 6573 | 1372 |
| 300 s seed 2 | 307 | 1/22/226 | 289 | 8712 | 100.0 | 7435 | 82 | 8411 | 717 |
| 300 s seed 0, no early stop | 309 | 1/22/226 | 289 | 8712 | 159.5 | 7405 | 91 | 7523 | 888 |
| 1800 s seed 0, no early stop | 1807 | 1/22/226 | 289 | 8712 | 27.0 | 7608 | 40 | 6185 | 1370 |
| Benjy's output (older engine) | - | 1/22/244 | 307 | 8696 | 755.0 | - | - | - | - |

- **P1 and P2 coverage** is the same in every run (1 and 22 uncovered). These shifts probably cannot be covered at all.
- **Seed spread at production's 30 s:** P3 uncovered ranges from 252 to 270. All three runs were still improving at
  the cut-off.
- **Coverage plateau:** P3 uncovered reaches 226 at about 125 s (seed 2), about 300 s (seed 0), and not by 300 s for
  seed 1 (227). The 1800 s run reaches 226 at 312 s and never improves on it.
- **After the plateau,** the 1800 s run only lowers the next term, the weekly-hours violation, from 66 h at 312 s to
  27 h at 857 s. Nothing changes after 1287 s.
- **Early stop:** production's 60 s no-improvement stop never fired, because some term kept improving.
- **Lower-ranked terms** (min-hours shortfall, fairness) are large and noisy across runs. They sit below coverage and
  weekly hours in the lexicographic order, so PATH has the most room there.

The sums over staff of per-person violations come from `summary.json` (`tools/summarize_runs.py`).

## Protocol

To match the Reuth and BL studies:

- Run production at its own 30 s setting, then at 300 s and 1800 s, with seeds 0–4 and the same cores as PATH.
- Report the lexicographic vector and the KPIs.
- Count win/tie/loss per seed on the first differing objective, and test with Wilcoxon.
