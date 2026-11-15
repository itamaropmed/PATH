# Onboarding notes from Nitzan Palgi (Slack DMs, 2026-10-25)

Consolidated from five DMs. The rules/objectives map is in `reuth_bl_rules_map.md`.

## Engine: CP-SAT, not Hexaly

CP-SAT is the production default for rehab (Reuth / BL / Soroka). Hexaly is legacy,
so `/algo-hexaly-benchmark` does not apply to rehab.

- Model: `rehabilitation_allocation/rehab_cpsat/` (overview `rehab_cpsat/MODEL.md`, objective `model/objective.py`)
- Engine selection: `rehabilitation_optimization_handler.py` reads `solver_engine` from the request; unset means CP-SAT
  (the BFF stamps it from its `SOLVER_ENGINE` env var)
- Time cap: `MAX_REHAB_SOLVER_TIME` env var (900 s cap; per-request default 60 s)

### Running

```bash
# BL, local
python -m rehabilitation_allocation.scripts.run_bl_cpsat --data-dir <BL csv dir> --time 300
python -m rehabilitation_allocation.scripts.run_bl_cpsat --input converted.json --time 300
# Soroka, local
python -m rehabilitation_allocation.scripts.run_soroka_cpsat
# Reuth: easiest is /algo-trigger-run-on-dev (dev cloud, pinned S3 input.json, CP-SAT by default)
```

## Algo run inputs/outputs (S3)

```
s3://opmed-history-reports-{env}-il/historical_runs/{tenant}/service_{tenant}/_{method}/{timestamp}/input.json
                                                                                                   /output.json
```
- IL region (rehab/Reuth) uses the `-il` bucket; US drops the suffix (`opmed-history-reports-dev`)
- `{env}` = `dev` / `prod`
- Reuth example: `s3://opmed-history-reports-dev-il/historical_runs/reut-users/service_reut-users/_rehabilitation/2026-08-09T11-34-14-701247/`

## Raw client data (prod AWS account, `AWS_PROFILE=prod`)

**Contains patient data. Nitzan: keep it in S3/local only.**

BL (Beit Loewenstein) rehab: `s3://opmed-raw-data-il/clalit/IN/rehab/IN/`
- `PatientList.csv`, `patientsCarePlan.csv`, `PatientCarePlan.csv`, `PatientCarePlanNewAddmision.csv`, `PatientsConstraints.csv`, `NewAddmishion.csv`
- `MainCareGiver.csv`, `GroupList.csv`, `GroupListSp.csv`
- `LV_TherapistAvailability_<timestamp>.CSV` (22 drops, Jun 23 → Oct 19), `TherapistAnAvailability{1-5}.csv`
- `bl_schedule.xlsx` (their schedule, Jul 6)
- No BL algo runs in `opmed-history-reports-*`; BL has not run through the BFF pipeline yet

Clalit Soroka rehab
- Input: `s3://opmed-raw-data-il/clalit/IN/soroka/rehab/in/`
- Run output (data_quality / response.json / schedule.xlsx): `s3://opmed-raw-data-il/clalit/IN/soroka/rehab/out/`
- Algo runs: `s3://opmed-history-reports-prod-il/historical_runs/soroka-users/`
- Dev mirror: `s3://opmed-raw-data-dev-il/clalit/IN/soroka/rehab/{in,out}/` (dev account)

Clalit surgery (block allocation)
- `s3://opmed-raw-data-il/clalit/IN/surgery/IN/`
- Older drops: `s3://opmed-clalit-raw-data/home/hospital/surgery/IN/` (Dec 2025)
- Dev algo runs: `s3://opmed-history-reports-dev-il/historical_runs/clalit-users/`

## Team Claude skills

Repo: https://github.com/Greatmix-AI/claude-marketplace (folder `skills/`)

```bash
npx skills add https://github.com/Greatmix-AI/claude-marketplace.git --skill '*' -a claude-code -g
```

Relevant for rehab: `/algo-trigger-run-on-dev` (dev-cloud solve on a pinned S3 input via the Dev Solve
GitHub Action), `algo-reuth-dev-trigger`.
