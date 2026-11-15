# BL rules, validation and docs: where each one lives

Paths are relative to `code/svc-algo-optimizations/` (branch `main`, dbf902e, 12 Nov 2026).

## Rules (what the model enforces)
| What | Path |
|---|---|
| Model spec: constraints and lexicographic objectives | `rehabilitation_allocation/rehab_model/Loewenstein/LOEWENSTEIN_PROJECT_SPEC.md` |
| CSV → `RehabilitationInput` conversion, `constraint_configuration` | `rehabilitation_allocation/rehab_model/Loewenstein/converter.py` |
| Constraints | `rehabilitation_allocation/rehab_model/Loewenstein/constraints/loewenstein_constraints.py`, `bl_shared_domain.py` |
| Objectives | `rehabilitation_allocation/rehab_model/Loewenstein/objectives/loewenstein_objectives.py` |
| Constants (codes, caps, buffers) | `rehabilitation_allocation/rehab_model/Loewenstein/constants.py`, `rehabilitation_allocation/rehab_kpi/loewenstein/constants.py` |
| Shared CP-SAT engine | `rehabilitation_allocation/rehab_cpsat/` (see `MODEL.md`) |
| Rules summary + Reuth mapping | `docs/02_bl_problem_and_rules.md`, `docs/reuth_bl_rules_map.md` |

## Validation and KPIs (how a schedule is checked)
| What | Path |
|---|---|
| Schedule validators | `rehabilitation_allocation/rehab_kpi/loewenstein/validators.py` |
| Client KPIs, statistics, unscheduled report | `rehabilitation_allocation/rehab_kpi/loewenstein/{client_kpis,statistics,unscheduled}.py` |
| Client-rule checker | `scripts/bl_check_client_rules.py` |
| Compliance check, response scoring, input verification | `rehabilitation_allocation/scripts/{check_bl_compliance,score_bl_response,verify_loewenstein_input}.py` |
| Billable-target proof | `scripts/bl_prove_billable_target.py` |
| Tests | `tests/rehabilitation_allocation_tests/test_loewenstein_*.py`, `test_bl_*.py`; `tests/rehab_cpsat_tests/test_bl_input_constraints.py` |

## Runners and deliverables
`rehabilitation_allocation/scripts/run_bl_cpsat.py`, `run_bl_scheduler.py`; `scripts/bl_render_deliverables.py`, `rehab_kpi/loewenstein/{report,report_html,schedule_xlsx}.py`; `scripts/bl_pseudonymize_input.py`, `bl_make_synthetic_export.py`.

## PATH on BL (Nitzan)
Branch `exp/path-study-bl` (`path/`, incl. `billable_step.py`); Dev Solve harness on `feature/reuth-path-benchmark-20261031` (`dev_solve/path_study.py`, `path_study_inputs_20261031.json`).

## Not on energy2
Client specs on Notion: "Constraints Document — Beit Loewenstein" (EN + HE) and "Beit Loewenstein Implementation". Jira: AL-1233, AL-1253, AL-1254–1258, AL-1210, AL-1278; DEVOPS-926/931/975.
