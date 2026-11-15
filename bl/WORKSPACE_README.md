# Beit Loewenstein (BL) rehab study: PATH vs CP-SAT

Beit Loewenstein (Clalit) rehab scheduling: the second site after Reuth (`~/studies/reuth`). The aim is to compare
PATH with Opmed's production CP-SAT model on real BL weeks, the same way as for Reuth.

Created 2026-11-10. Nothing has run here yet. The data and the up-to-date code still have to be brought in (see `docs/01`).

## Folder layout

| Path | What |
|---|---|
| `docs/01_access_and_data_checklist.md` | **Start here.** Every access, file and piece of code needed, where it lives, who has it, and its status |
| `docs/02_bl_problem_and_rules.md` | The BL problem: input files, week, rules, objective, and how the converter turns the CSVs into the solver input |
| `docs/03_what_runs_on_bl_today.md` | What Opmed runs on BL now: engine, model version, the delivered schedule, CP-SAT numbers, memory, and Nitzan's PATH branches |
| `docs/04_slack_sources.md` | Nitzan's messages and tickets this is built from, with links |
| `docs/05_plan_path_vs_cpsat.md` | The plan for the comparison, and what PATH needs for BL |
| `docs/reuth_bl_rules_map.md` | Nitzan's map of where the Reuth and BL rules live (code, Notion, Jira, Slack) |
| `data/raw/` | The BL CSV export from S3 (owner-only; patient data) |
| `data/converted/` | Converted `RehabilitationInput` JSONs, one per week |
| `code/` | Up-to-date `svc-algo-optimizations` (main plus the PATH branches) and `path/` |
| `runs/` | Experiment outputs |

`data/` and `runs/` are readable by the owner only. The BL data is patient data: keep it in S3 or on this server only.

## Status (2026-11-10)
- [ ] Prod AWS access to `s3://opmed-raw-data-il/clalit/IN/rehab/IN/` (or the converted inputs from Nitzan)
- [ ] BL raw export copied to `data/raw/`
- [ ] Code updated to current `main` (`b541b09` or newer) plus the `exp/path-study-bl` branch, on energy2 and energy1
- [ ] Docker image rebuilt from the new code (the `models` package moved past 7.6.1)
- [ ] Weeks chosen, inputs converted, and the CP-SAT baseline reproduced
- [ ] The BL crash Nitzan saw with PATH, understood and fixed
- [ ] PATH vs CP-SAT runs

## Data on disk (12 Nov 2026)
Copied from the DS workspace pod (S3) via the Mac. Owner-only permissions.
- `data/raw/` (1.9 MB, 48 files): BL client export from `s3://opmed-raw-data-il/clalit/IN/rehab/IN/`, incl. `TreatmentList.csv`, `TherapistList.csv`, `bl_schedule.xlsx`, all `LV_TherapistAvailability_*` drops.
- `data/converted/history_runs/` (83 MB): BL runs from `s3://opmed-history-reports-dev/historical_runs/beit-loewenstein/` (`devrun-gha-nitzanpal`, `devrun-nitzan_opmed_ai`); 70 inputs, 44 outputs. Reference: `2026-10-19T17-31-53-560683`, CP-SAT objective 25623, 108 unfulfilled.
- `runs/nitzan/path_study/` (15 MB): Nitzan's PATH runs (`<sha12>/seed-<n>/`: result, schedule, feasibility, progress.log).
- `data/path_study_fixtures/`: empty. `dev-solve/` listing is AccessDenied for the DS workspace role; the BL fixture is the same input as the 2026-10-19T17-31-53 run.
- `s3://opmed-history-reports-dev/path_studies/`: nothing returned.
- `code/svc-algo-optimizations/`: cloned from a git bundle (12 Nov; energy2 has no GitHub access). Branches: main (dbf902e), exp/path-study, exp/path-study-bl, exp/path-flex-groups, feature/reuth-path-benchmark-20261031. To update: new bundle from the Mac, then `git fetch <bundle>`.
