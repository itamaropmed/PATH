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
  `iteration_limit=0`, the constraint-checker mode that find-provider uses. It gives the production objective
  vector for any schedule, from production or from PATH, so both are ranked by the same lexicographic order.
- **Check:** `prod_score` on a run's own `output.json` must reproduce that run's `result.json` objective.

## Protocol

To match the Reuth and BL studies:

- Run production at its own 30 s setting, then at 300 s and 1800 s, with seeds 0–4 and the same cores as PATH.
- Report the lexicographic vector and the KPIs.
- Count win/tie/loss per seed on the first differing objective, and test with Wilcoxon.
