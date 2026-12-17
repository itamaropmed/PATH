# 08 · Discovery & Scheduler Guide (Mayo Rochester Radiology CT): what it changes for us

Source: the Notion page "Discovery & Scheduler Guide - Mayo Rochester | Radiology CT" (this is "Tal's Guide"), exported
by Benjy and sent on Slack on 2026-12-17, with the CT scheduler's master workbook *Scheduling workflows.xlsx* (8 tabs). The guide is
caught up through 2026-10-15 and is still a draft for the CT scheduler's sign-off. Raw copies, which name staff, stay on energy2
under `data/notion/` and `data/raw/`, not in git.

Benjy's guidance: the original Excels and what was finally implemented contradict each other in places because of
product decisions. Use the input as a stress test with many constraint types; exact rule values matter less. A real
schedule with real Mayo input is being set up, and Benjy can send that input when it is ready.

## How the real schedule is built (layers, each locked before the next)

1. **Holidays:** yearly, done by hand with a fairness tracker. Opmed has a separate holiday layer that is not in the app.
2. **Full-week PTO:** by seniority rounds, with weekly caps per group.
3. **12 h grid:** every 6 months, fixed pattern, with Gonda Red first, then Blue.
4. **6-month sign-ups:** non-regular shifts, specialty 10 h rotations, permanent and non-permanent 10s, point days
   off, floor lead and triage.
5. **Monthly generation** of the 8/10 group: 8 h shifts in a fixed priority order, floats last. The expected result is
   **15–18 unfilled 8 h weekday shifts per day** (a shortage of about 37 techs); the best run reached 12.57 per day.
6. Post-publish trades are out of scope.

Allocation order across groups: 12 h first (Gonda first), then 10s and 8s together, then floats. Published segments lock.

## Rules that matter for the PATH model

| Rule | Guide | Our 24-week input |
|---|---|---|
| Work week | Wed–Tue pay week; pay periods 2 weeks, anchored 2026-02-25 | Same anchor and cycle start |
| 12 h FTE | 0.9 = exactly 3 shifts/week, 0.6 = 2 (hard) | Max shifts 3/2 per week; weekly floor soft |
| 8/10 FTE | At least FTE per pay period; extras allowed, maximum undefined; extras Mon–Fri only, spread evenly | 40 h strict weekly cap with carry-over 0.2; 14-day floor soft |
| 8 h vs 10 h week | A whole Wed–Tue week is all 8 h or all 10 h (except 0.75 FTE) | Forbidden pay-week dependency 8 h vs 10 h |
| Rest | 12 h: 11.5 h (the CT scheduler said 11 h, open); 8/10: 10 h, a 17:00 end to a 06:30 start allowed | 11.5 / 10 per shift |
| Day/night | 12 h: no day shift followed by an overnight, no AM followed by a PM next day (direction still open) | 4287 forbidden AM→PM pairs |
| Consecutive days | 12 h max 3; 8/10 Yonatan applied 3, the CT scheduler says 4–5 (open) | 3 for 12 h groups, 5 global |
| Weekend block (12 h) | Fri+Sat+Sun worked by one person and never split; overnight weekend Thu–Sat; a weekend tech works no weekdays that pay week | Forbidden pay-week dependency weekend vs weekdays |
| Weekend frequency | Every 4th weekend for Blue, hard per the guide; fixed rotation table; named exceptions | Soft fairness: 12Hr Weekends ≤ 1/28 d, Blue weekend ≤ 2/28 d |
| PTO | No work during full-week PTO; for 8/10 no weekend on either side of a full PTO week | PTO hard; the adjacent-weekend rule is not in the input |
| On-call | 3.5 h on-call: same tech all week, no hours, no rest after; 12 h weekend on-call Sat implies Sun | Required linked groups, capacity-exempt, rest-exempt |
| Duration × skill | Some techs do 10 h shifts only on specific scanners (composite skills such as "HPS 10 Hour") | Not in the input (status 🟡, not built) |
| Combined scanners | Jobs that need both skills (e.g. two scanners covered by one tech) | `skills_mode: all` |
| Fixed patterns | Overnight trio, permanent overnights, RIS rotation, named pairs and individuals | Mostly UKG mandatory pins |
| Specialty 10 h rotations | Full Wed–Tue weeks on a fixed weekday grid; set days off ignored | Not modelled as rotations |

Soft preferences for the 12 h group, in the CT scheduler's order: every 4th weekend; 3 days in a row; balance non-weekend Fridays;
same scanner and hours for the week. Then consistent start times, avoid Mon + Fri, spread extras, rotate sites.

## Implications

- **Coverage gap vs reality.** Our input leaves about 226 low-priority shifts uncovered over 24 weeks (about 1.3 a
  day). the CT scheduler expects 15–18 unfilled 8 h weekday shifts a day. The 24-week input clearly under-represents the real
  shortage, or its 8 h demand differs from the real one. The real Mayo input Benjy offered would settle this.
- **Rules missing from the input** that make good stress tests for PATH, because they are per-person and per-week
  (they fit inside a tech-week block):
  - the PTO-adjacent weekend rule;
  - duration × skill;
  - specialty rotations as whole-week patterns;
  - the hard every-4th-weekend rule for Blue;
  - extras only Mon–Fri.
- **Lexicographic order.** The guide's objective order (fill all shifts, then each tech's weekly capacity, then the
  weekend rule, then soft preferences) agrees with the production engine's: coverage first, then hours and floors,
  then fairness.
- **Contradictions (guide §7):** rest 11 vs 11.5 h, weekend rule wording, max consecutive days for 8/10 (3 vs 4–5),
  day/night direction, planning horizon (12 weeks vs 6 months). For a stress test, keep the input's values and note
  the alternative values as variants to run.

## Scheduling workflows.xlsx (the CT scheduler's master workbook)

The raw file is on Itamar's Mac. Its 8 tabs are on energy2 as CSV, in `data/raw/scheduling_workflows_csv/`
(owner-only):

| Tab | Content |
|---|---|
| Tech Location Choices | Roster: name, initials, FTE, non-regular sign-up eligibility, an X per scanner/role skill; grouped as 12 h, permanent 10 h, 8/10 and trainees (135 rows, FTE sum 124.4) |
| Schedule View | Weekly shift template Wed–Tue with paid hours per day: about 375 shift slots a week (8 h, 10 h and 12 h shifts), 10–12 on weekend days |
| 12hr Rotations | Overnight X/Y/Z rotation and the other 12 h patterns |
| Shifts (Non-reg.10hr.patterns) | Non-regular rotations (weekend 8 h/10 h, procedure call, on-call) and the specialty 10 h grids |
| Non-reg sign-up Example | A filled example of the 6-month non-regular sign-up |
| Sign-up Cadence | When each layer is prepared and posted |
| Full Week PTO Processes | The PTO request rules and caps |
| Sheet2 | Holiday counts per tech |

**Demand check:** the 24-week Gen2 input has 376 positions a week (72 Wed, 65 Thu, 65 Fri, 12 Sat, 14 Sun, 72 Mon,
76 Tue). That matches the workbook template's ~375 a week, so the input's demand is realistic. The input's weekly
capacity (sum of `max_hours` 4,833 h, against about 3,725 demanded hours a week) is what keeps its unfilled count far
below the CT scheduler's 15–18 a day. The real shortage comes from fewer available techs (PTO, trainees, specialty rotations), from
skills, and from the duration × skill rules, none of which the input fully carries.
