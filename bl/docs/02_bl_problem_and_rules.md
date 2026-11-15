# Beit Loewenstein: the problem and the rules (as the code implements them)

Read from `svc-algo-optimizations` `main` `b541b09` (9 Nov 2026):
- the converter: `rehab_model/Loewenstein/converter.py`;
- the constants: `rehab_kpi/loewenstein/constants.py`;
- the engine: `rehab_cpsat/MODEL.md`.

The client spec is in Notion (links in `reuth_bl_rules_map.md`). Where the spec and the code differ, the code is what runs.

## 1. The problem
- One **week** of rehab treatments for Beit Loewenstein's patients: **Sunday–Thursday (5 days)**, **08:00–16:00** for everyone, on a **15-minute grid**.
- **Decisions:** for each patient, which treatments happen, on which day and time, for how long, and with which therapist(s); and which group sessions they attend.
- **Engine:** the same CP-SAT engine as Reuth (`rehab_cpsat`). BL's rules arrive as input data written by the BL converter, not as separate code.

## 2. From the CSV export to the solver input
`convert_bl_csvs_to_input(data_dir)` does the following:
1. **Reads the export:**
   - `PatientList`, `patientsCarePlan`, `PatientCarePlanNewAddmision`, `TreatmentList`, `TherapistList`, `MainCareGiver`, `PatientsConstraints`, `GroupList`/`GroupListSp`;
   - the newest batch of `LV_TherapistAvailability*` / `TherapistAnAvailability*` files (stale drops are discarded).
2. **Sets the week:** the Sunday of the earliest date in `PatientsConstraints.csv`.
3. **Builds patients and their unavailability.** Patients with no availability are excluded, and their demand is recorded as excluded.
4. **Turns the care plan into weekly demand per treatment code:**
   - optional group codes are redirected;
   - shorter catalog lengths of the same treatment are offered on the same demand (AL-1253: e.g. PT 45 min = code 21, 30 min = code 20). After the solve a shortened session is re-coded, and the planned code is kept in `scheduling_metadata`.
5. **New admissions:**
   - the admitting doctor's visit (code `395`) is scheduled;
   - the nursing admission code is `392`, with companion codes `402/404/407/431` inside admission windows;
   - `PatientList` bookings win over a stale `NewAddmishion.csv` (AL-1256).
6. **Therapist eligibility policy per category** (from `MainCareGiver`):
   - PT (19), OT (20), Speech (29) are **substitutable**: the primary is preferred, other unit therapists of the same category are allowed (Speech allows any same-category therapist);
   - Psychology (21), Doctor (24), Social work (65) need **the primary only**; if the primary is missing, the demand is dropped;
   - other categories (e.g. nurse 22) lock to the primary when there is one, otherwise any therapist of the category.
7. **Builds group instances** from `GroupList`/`GroupListSp`:
   - slot, leaders and max patients;
   - two rows of one group at the same hours with disjoint leaders are **parallel sessions**;
   - a leader's own calendar block on the group's slot is released (a `reserved_group_leader:` entry).
8. **Writes a `RehabilitationInput`** with the typed fields and the `constraint_configuration` knobs below, plus a data-quality report listing every dropped row and why.

## 3. Hard rules

| Rule | Value | Field or knob |
|---|---|---|
| Working window | 08:00–16:00, Sun–Thu | availability |
| Max sessions per patient per day | **6** | `MAX_PATIENT_SESSIONS_PER_DAY` |
| Max idle gap between a patient's sessions | **30 min** (ideal gap 15) | `max_gap_minutes`, `ideal_gap_minutes` |
| Lunch | a free **15 min** somewhere in **12:00–13:15** on days that span midday (AL-1254) | `lunch_break` |
| Unstaffed (self-work) sessions | ≤ **2** per patient-day | `max_unstaffed_sessions_per_patient_day` |
| Partial days | at most **1** day below the billable threshold per patient | `max_days_below_billable_threshold=1` |
| Non-preferred days | a non-preferred day may be used only once every preferred day is used, and must then be billable (≥ 3) | `preferred_days_by_patient`, `non_preferred_day_min_billable=3`. **Hard in CP-SAT**; legacy Hexaly had it soft |
| Therapists | eligible set per category policy (above); no double booking; inside availability minus unavailability | `eligible_providers` |
| Listed-patient caps | per-therapist caps from `TherapistList` (e.g. PT hard cap, AL-1212) | capacity rules in `constraint_configuration` |
| Unit therapists | marked for the fallback rule | `unit_provider:<id>` |
| Gym | **15** concurrent patients | resource `gym` |
| Preparation buffers | gym 15 min, pool 30 min, from `GroupListSp` PreparationTime columns (AL-1255, AL-1258) | per-code gap buffers |
| Groups | held within min and max patients; **closed** groups (multiplier 3) seat only their declared members; **open** groups multiplier 0.5; parallel rows are separate instances | `group_treatments` |
| Group weekly cap | a patient attends each group code at most its weekly care-plan count | `group_weekly_cap:` |
| Weekly treatment-day cap | `CountTreatDaysPerWeek` per patient: **soft**, may be exceeded only if no other patient loses a billable day within their cap (AL-1233) | `max_days` + `allow_days_over_cap=1` |
| Same code once per day | one session of a code per patient-day | validator `check_same_code_once_per_day` |

## 4. Objective (lexicographic, then weighted)
1. **Priority phase:** closed groups (priority 1) are filled first.
2. **Billable-days presolve** (`billable_presolve=1`), with the cap rule (AL-1233), in two steps:
   - maximise **capped billable days**, Σ_p min(billable days_p, cap_p), and hold it;
   - then maximise **total billable days**, which may now include days above a patient's cap.

   Known floors can be passed in (`capped_billable_days_floor`, `billable_days_floor`) to restart from a reached total.
3. **Final weighted phase:** unfulfilled sessions, the daily goal, therapist preference, gaps, and so on. It uses the engine's default weights, as Reuth does, unless the input sets `objectives`.
   - **Daily goal:** each treatment day should hold individual sessions from at least **2** of PT, OT, Psychology and Speech. **Soft**, penalty 30 per day (`daily_goal_code:`).
   - **Billable day:** ≥ 3 individual treatments (`billable_day_threshold=3`).

**Key difference from Reuth.** On BL the billable-days steps are **not proven optimal** within the time limit: the model is large, with 84k variables after presolve on 18–22 Oct. Nitzan suggested PATH's gain may be larger on BL for exactly this reason. The bound has to bound this step too.

## 5. KPIs and checks used on BL schedules
- **Validators** (`rehab_kpi/loewenstein/validators.py`):
  - working hours, min individual treatments, max non-billable days, max self-work per day, gap buffers, group preparation;
  - hard and soft capacity rules, must-schedule, allowed windows, primary-therapist policy, device without therapist;
  - same code once per day, max treatments per day, weekly day cap, preferred-first order, non-preferred day billable;
  - group capacity and group leadership.
- **Client KPIs:** fill rate per discipline, billable days, gym at end of day, and others (`client_kpis.py`, `report.py`, `schedule_xlsx.py`, `report_html.py`).
- **Independent checker:** `scripts/bl_check_client_rules.py` reads the raw export and the response only.
