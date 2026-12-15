# 06 · What the Notion pages add

Read in the Notion app on 2026-12-15 (Algo Team → Staffing Optimization). Raw copies, which include staff
initials, are on energy2 under `data/notion/` and are not in git.

| Page | Status |
|---|---|
| Staffing- Mayo Requirements & Support Final (Benjy, edited Dec 9) | Read |
| Radiology CT Contraints List (Benjy, edited Nov 3) | Read: per-rule source, how the BFF passes it, UI/BFF/algo gaps, whether UKG can supply it |
| Staffing Engine Functionality (Benjy, July 2026) | Read: the model's formal description |
| Discovery & Scheduler Guide ("Tal's Guide") | **No access** from Itamar's account; the CT list marks it "No access" too. The CT list cites its sections for each rule, so its content reaches us through that page |

## Rules that sharpen docs/03

- **Rest hierarchy.** An exempt shift owes 0 rest (on-call). Otherwise the policy-group rest for that duration tag
  applies, and otherwise the shift's own `min_gap_hours`. Group overrides set the day group to owe 0.5 h after a
  10 h shift and the night group 1.5 h. Default rest per duration is always hard.
  - This hierarchy is the likely reason Benjy's output breaks 6 "rest owed" constraints under main 2591c0c while it
    passes `validate.py`, which only checks per-shift gaps.
- **Max consecutive days.** A day counts as worked if a shift *starts* on it. 12 h techs may work at most 3 in a row.
- **Required links.**
  - 3.5 h on-call: whoever takes one does the rest of that week's.
  - 12 h on-call: Saturday implies Sunday.
  - The same tech stays on the same scanner all week (Wed–Tue).
- **Pay-week exclusivity.**
  - 8&10 techs work only 8 h or only 10 h shifts in a Wed–Tue week (RH-2516).
  - The 12 h Fri–Sat–Sun weekend block excludes weekday shifts that pay week (RH-2517).
- **12 h techs' weekly floor.** They must hit their FTE exactly each week (0.9 = 3×12, 0.6 = 2×12). This is soft
  (`min_capacity_hours`), because the floors need 2,664 h over two weeks but the 12 h shifts offer only 2,478 h, so some
  must come out short.
- **8&10 techs' 14-day floor.** It equals the 2-week cap (FTE × 80 h), but 8.5 h and 10.5 h clock lengths can't sum to
  it exactly; paid hours are stored in the app but not sent. PTO is charged at cap ÷ 5 per day.
- **Other limits.** At most 2 nights in a row; at most 5 shifts a week (3 and 2 for the 12 h groups); at least 2 days off.
- **On-call.** It counts toward neither hours, days nor shifts. Regular and 3.5 h on-call may not overlap; regular and
  12 h on-call may.

## Objectives (soft, in the order the model ranks them)

- **Shift priority.** 10 h shifts first, then floor lead and lead scanner, then the rest.
- **Fairness per type, as time between assignments** (stricter than a frequency):
  - 12Hr weekend ≤ 1 / 28 d;
  - Blue techs one weekend per 4 weeks, per person;
  - 3.5 h on-call 7 / 14 d;
  - 12 h on-call 2 / 14 d;
  - Fri AM 12 h ≤ 1 / 14 d.
- **Prefer consecutive days** for 12 h techs. Pairs count only within a Mon–Sun week.
- **Prefer block continuity** (same scanner and hours all week).
- **Preferred skills** to fill a shift from a named group first.

## Not supported, so not in the input

- An 8&10 tech on a full-week PTO works neither adjacent weekend (RH-2521).
- Extra shifts above FTE only Mon–Fri and spread evenly (RH-2519).
- Mon + Fri in one week is unpreferred (RH-2523). It is in this input as UNPREFERRED dependencies although it is marked
  "not for initial delivery".
- Pending PTO and preferred unavailability.

## Model facts (Staffing Engine Functionality)

- **Decisions.** One boolean per eligible (staff, sub-shift); everything else is derived.
- **Sub-shifts.** One per unique position group (role, sorted skills, skills mode, required), with id
  `{shift}__{i}`. A shift with ≥2 groups forms a cluster with shared demand.
- **Preprocessing.**
  - PTO becomes a virtual shift pinned to the person: APPROVED is mandatory, PENDING is preferred.
  - Consecutive shifts with a mutual REQUIRED link merge for the main solve.
- **Hard.**
  - Mandatory pins, per-sub-shift demand caps, skill reservation, and the no-overlap and rest window.
  - The carry-over caps (1-week ⌊base·(1+co)⌋, 2-week ⌊2·base⌋).
  - Per-type limits (rolling hours, consecutive per type, fairness per type).
- **Softenable by strictness.** Weekly hours, shifts per cycle, days off and consecutive days. FLEXIBLE raises the
  cap and penalizes the overshoot at offsets +100 or +1000.
- **Lexicographic stack** (lower weight = higher priority):
  1. broken REQUIRED/FORBIDDEN relations (0);
  2. uncovered shifts per priority (1.5 − 1/p);
  3. missing demand per priority (2.5 − 1/p);
  4. low-priority staff usage (3.5 − 1/p);
  5. preferences = overtime + 8·unpreferred − 8·preferred (4);
  6. capacity deviation (5);
  7. then the soft-rule violations, consecutive days, block continuity, baseline deviation and balance.
- **Time limit.** min(request, `MAX_STAFF_ROSTERING_SOLVER_TIME`), default 30 s, plus the optional no-improve stop.

## Related page to look at

- "Radiology CT staffing - Human vs GPT vs Opmed" (Rehab Optimization, edited Dec 14). It compares schedules on CT and
  may hold the human baseline.
