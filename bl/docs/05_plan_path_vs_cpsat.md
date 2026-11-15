# Plan: PATH vs CP-SAT on Beit Loewenstein

The aim is the same protocol as Reuth (`~/studies/reuth/package/reuth_path_study/REPORT.md`):
- the same production model, budget and core count for both methods;
- seeds;
- every schedule re-checked in production;
- a lower bound.

## Steps
1. **Code.**
   - Update `code/svc-algo-optimizations` to current `main`, plus `exp/path-study-bl` (or rebase it on `main`).
   - Rebuild the image (`models` > 7.6.1).
   - energy2 can't pull from GitHub: either add a token or SSH key on the server, or copy the repo over from a machine that can.
2. **Data.**
   - Copy the BL export to `data/raw/<drop date>/`, or take the converted inputs from Nitzan.
   - Convert each chosen week to `data/converted/<week>.json`.
   - Keep the data-quality report next to each input.
3. **CP-SAT baseline.** Reproduce Opmed's run per week: `run_bl_cpsat --input`, the same time limit (3 h for the delivered week), 16 workers. Score with `score_bl_response` and `bl_check_client_rules`.
4. **PATH on BL.** Start from Nitzan's `exp/path-study-bl`, which already mirrors the BL weekly rules and searches the billable presolve. To do:
   - find and fix the crash he reported;
   - bring in the improvements from the Reuth study that aren't in his branch;
   - bound memory (it grows over 3 h).
5. **Bound.** Extend `bound.py` to BL's tiers:
   - the capped billable days, then total billable days, then the weighted objective;
   - the daily goal and soft day caps priced as in the master;
   - here the bound matters most, because CP-SAT doesn't prove the billable step.
6. **Runs.** For each method, at 16 cores (production) and more:
   - 3 seeds, a 3-h budget (as the delivered run);
   - report billable days (capped and total) and the final objective over time;
   - the KPIs and client checks of every saved schedule, against CP-SAT and the delivered schedule.

## What BL adds compared to Reuth (to check in PATH)
- **Cross-day rules the patient-day master must carry:**
  - weekly day caps, soft with over-cap allowed;
  - capped billable days;
  - preferred-first days (hard);
  - non-preferred days must be billable;
  - at most 1 partial day;
  - group weekly caps.
- **Daily goal** (2 of PT/OT/Psych/Speech, soft), lunch, unstaffed sessions ≤ 2, up to 6 sessions per day.
- **Shorter catalog lengths** with re-coding after the solve.
- **Groups:** closed/open (multipliers 3 and 0.5), parallel instances, reserved leaders, preparation buffers; and co-led groups (AL-1278).
- **Admissions:** the doctor's visit and the nursing companion windows.
- **Size:** ~84k CP-SAT variables after presolve and a large pathway pool, so memory needs bounding (Nitzan's branch caps the pool per patient-day and rebuilds the LP above 60k columns).
