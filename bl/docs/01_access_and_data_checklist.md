# BL: accesses, data and code needed

Sources: Nitzan's Slack messages (see `04_slack_sources.md`) and the `svc-algo-optimizations` repo as of `main` `b541b09` (9 Nov 2026).

## 1. Accesses

| # | Access | For | Who | Status |
|---|---|---|---|---|
| A1 | **Prod AWS account** (`AWS_PROFILE=prod`), read on `s3://opmed-raw-data-il/clalit/IN/rehab/IN/` | The BL raw CSV export | Ofir Haim (DevOps), as for Reuth | ? (for Reuth you downloaded with your own login) |
| A2 | Dev AWS account (`opmed-history-reports-dev`, `path_study/` prefix) | Artifacts of Nitzan's PATH Dev Solve runs on BL (result/schedule/feasibility/progress per seed) | Ofir / Nitzan | not requested |
| A3 | GitHub `Greatmix-AI/svc-algo-optimizations` from energy2/energy1 | Update the code to current `main` and fetch the PATH branches | You (a token or SSH key on the server); energy2 can't pull today ("could not read Username") | blocked |
| A4 | Notion: "Constraints Document — Beit Loewenstein" (EN + Hebrew) and "Beit Loewenstein Implementation" | Client spec and calibration decisions | Already in your Opmed Notion; links in `reuth_bl_rules_map.md` | have |
| A5 | Dev Solve GitHub Action (`dev-solve.yml`) | Run CP-SAT or PATH on BL in Opmed's dev cloud, as Nitzan does | Opmed GitHub; skill `/algo-trigger-run-on-dev` | optional |
| A6 | Jira AL board (AL-1233, AL-1253, AL-1254–1258, AL-1210, AL-1278) | The BL rule changes after the spec | Have | have |

## 2. Data

**Raw export** (prod S3; patient data, keep it in S3 or local): `s3://opmed-raw-data-il/clalit/IN/rehab/IN/`

| File | Content |
|---|---|
| `PatientList.csv` | Patients (+ admission bookings, which win over `NewAddmishion.csv`, AL-1256) |
| `patientsCarePlan.csv`, `PatientCarePlan.csv` | Weekly care plan per patient (treatment codes and counts) |
| `PatientCarePlanNewAddmision.csv`, `NewAddmishion.csv` | New-admission plans and the admitting doctor's visit |
| `PatientsConstraints.csv` | Patient unavailability (US dates, 12-hour clock); **sets the target week** (earliest date → that week's Sunday) |
| `MainCareGiver.csv` | Each patient's primary therapist per category |
| `GroupList.csv`, `GroupListSp.csv` | Group sessions: slots, leaders, max patients, preparation times |
| `LV_TherapistAvailability_<timestamp>.CSV` | Therapist availability, 22 drops (23 Jun → 19 Oct); EU dates, 24-hour clock |
| `TherapistAnAvailability{1-5}.csv` | Therapist unavailability |
| `bl_schedule.xlsx` | BL's own schedule (6 Jul): a human baseline |
| **`TreatmentList.csv`, `TherapistList.csv`** | **Also required by the converter** (`_find_csv(..., 'TreatmentList' / 'TherapistList')`). Nitzan's list doesn't mention them; check they are in the folder |

- **No ready inputs:** there are **no BL algo runs** in `opmed-history-reports-*`, because BL doesn't go through the BFF. There is no `input.json` and `output.json` like Reuth's 30 runs; each week is converted from the CSVs (see `02`).
- **Weeks known from Slack:**
  - 18–22 Oct ("the client's real week", the delivered schedule);
  - Nitzan's "last three weeks" PATH runs;
  - the earlier calibration exports from 30 Jun and 6 Jul;
  - the 30 Aug calendar (branch `feature/bl-aug30-calendar-20260913`).

**From Nitzan (faster than rebuilding):**
1. The converted `RehabilitationInput` JSONs for the weeks he runs, plus the S3 keys of his Dev Solve custom fixtures.
2. The CP-SAT reference results per week (objective, billable days, KPI report) and the delivered 18–22 Oct schedule.
3. His PATH-on-BL runs: the `path_study/<input-sha>/seed-*/` artifacts (one finished and beat CP-SAT; six were OOMKilled), and the crash he saw on 31 Oct (logs, input, branch and commit).

## 3. Code

| What | Where | Note |
|---|---|---|
| Production engine (CP-SAT, shared with Reuth and Soroka) | `rehabilitation_allocation/rehab_cpsat/` | Overview in `MODEL.md` (partly stale); objective in `model/objective.py`; billable presolve in `model/billable_presolve.py` |
| BL converter (CSVs → `RehabilitationInput` with BL's rules) | `rehabilitation_allocation/rehab_model/Loewenstein/converter.py` | 2,300 lines; BL constants in `rehab_kpi/loewenstein/constants.py` |
| BL runner on CP-SAT | `python -m rehabilitation_allocation.scripts.run_bl_cpsat --data-dir <csv dir> --time 300`, or `--input converted.json` | Goes through the production dispatch (`run_rehab_model_handler`), engine `cpsat` |
| BL scoring of any schedule | `scripts/score_bl_response.py` (`--input --response`), `rehab_kpi/loewenstein/` | Validators, KPIs, xlsx and HTML report |
| Independent client-rules checker | `scripts/bl_check_client_rules.py EXPORT_DIR RESPONSE_JSON` (repo root) | Reads the raw CSVs, independent of the converter |
| Billable-days proof | `scripts/bl_prove_billable_target.py INPUT TARGET SECONDS WORKERS` | Proves or refutes "≥ TARGET billable days" |
| Pseudonymise and render | `scripts/bl_pseudonymize_input.py`, `scripts/bl_render_deliverables.py` | Pseudonymise before moving data around |
| Synthetic export | `scripts/bl_make_synthetic_export.py OUT_DIR` | Made-up patients in BL's real file layout: **good for developing PATH without patient data** |
| Input checks | `rehabilitation_allocation/scripts/verify_loewenstein_input.py`, `check_bl_compliance.py` | |
| Legacy Hexaly BL model | `rehab_model/Loewenstein/LoewensteinModel.py`, `LOEWENSTEIN_PROJECT_SPEC.md`, `run_bl_scheduler.py` | Legacy; rehab runs on CP-SAT (Nitzan, 25 Oct) |

**PATH in Opmed's repo** (Nitzan's experiment branches; your PATH code ported):

| Branch | Head | What it is |
|---|---|---|
| `exp/path-study` | `4d0363b` (4 Nov) | PATH as `path/` in the repo, plus `path/dev_solve_entry.py`: a Dev Solve run with `devrun_fixture` runs `python -m path.path_runner --cores <cpus> --seconds <T> --seed <random>` and uploads artifacts to `s3://<history bucket>/path_study/<input-sha12>/seed-<n>/` |
| **`exp/path-study-bl`** | `4169c4a` (2 Nov) | **PATH on the BL model.** It sits on the AL-1233/AL-1253 stack ("the model the delivered Oct 22 BL schedule was solved with"). The master mirrors BL's weekly rules: soft day caps including over-cap, and the capped billable-days presolve's caps and floors. PATH also searches production's billable-days presolve step (`path/billable_step.py`). Memory fixes: pathway pool capped per patient-day, CG master rebuilt above 60k columns, solvers freed between phases |
| `exp/path-study-3b` | `645820d` (3 Nov) | PATH on ThreeBirds |
| `exp/path-flex-groups` | `43d9f79` (4 Nov) | PATH with co-led and flexible groups (AL-1278), group-staffing tests, bound matching production's resources |

Both AL-1233 (#627) and AL-1253 (#629) **are now merged in `main`**, so current `main` is BL's production model.

## 4. Compute

| Where | Limit | Note |
|---|---|---|
| Dev Solve (dev-US) | 16 workers, 15 CPU, **24 GiB → 28 GiB** pending (opmed-charts #1152, DEVOPS-975) | BL CP-SAT with the soft day cap OOMed at 16 GiB (DEVOPS-926); PATH on BL OOMed at 24 GiB over 3h+ runs |
| Prod-IL algo worker | 6 GiB | Not sized for BL; BL doesn't run in prod |
| energy2 / energy1 | 128 cores (~? GB) / 256 cores, 1 TB | No memory limits beyond the machine |
