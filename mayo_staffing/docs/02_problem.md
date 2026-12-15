# 02 · The Mayo CT staffing problem

Assign CT technologists to shift positions for 24 weeks (Wed 2026-11-04 to Tue 2027-04-20, 168 days, Wed–Tue pay
weeks anchored at 2026-02-25).

## Size

| | |
|---|---|
| Shifts (one per pattern per day) | 7360, from 87 weekly patterns, one site |
| Positions (heads) | 9024; 5697 shifts need 1 person, 1662 need 2, 1 needs 3 |
| Sub-shifts | Identical positions of a shift form one sub-shift `{shift}__{i}` with a headcount (production converter) |
| Shift lengths (h) | 8.5 ×3603, 12.5 ×1585, 10.5 ×1526, 12 ×282, 3.5 ×163 (on-call), 10, 9.5, 10.25, 9, 1, 8, 16.5, 4.5 |
| Kinds (tags) | day 6999, night 335, weekend 1617, on-call 211 (3.5h 163, 12h 48), holiday 35, Blue weekend 480, 12Hr Weekends 401, Fri AM 12h 206 |
| Priority | P1 1401 shifts (10h first), P2 2108 (floor lead / lead scanner), P3 3851 |
| Staff | 132: 107 TECH, 18 LEAD, 3 imaging specialists, 3 assistant supervisors, 1 admin; 130 placeable |
| Policy groups | `group-8-10` 88 people, `group-12h-0.9` 41 (max 3 shifts/week), `group-12h-0.6` 3 (max 2) |
| Weekly hour caps | 40 h ×66, 36 ×46, 32 ×8, 20 ×5, 24, 30, 19 |
| Skills | 60 scanner/seat skills, about 11.6 per person; 6664 shifts need a scanner skill |
| Pins from UKG | 1185 mandatory (rotations, holidays), 380 preferred; 95 pins downgraded because skills/links make them impossible |
| PTO | 12 people, 43 approved periods; all 132 have dated availability windows |
| Linked shift groups | 236 required (call weeks, weekend pairs, multi-day patterns), 4287 forbidden (12h AM then PM next day) |
| Group dependencies | 73, per pay week: forbidden (8h vs 10h mix; 12h weekend vs weekdays) and unpreferred (Mon + Fri) |

## Baseline result (production engine, Benjy's run)

| | |
|---|---|
| Positions filled | 8696 / 9024 (96.4%) |
| Shifts fully covered | 7095 / 7360 (96.4%) |
| By priority (positions) | P1 1503/1504, P2 3198/3220, P3 3995/4300 |
| Staff used | 119 |
| Independent hard-rule check (`tools/validate.py`) | 0 violations: skills, lengths, availability, PTO, overlap, rest, pins, linked groups |
| Reported soft overruns | 1125: min weekly hours 578, fairness caps (12Hr weekends 188, Blue weekend 81, Fri AM 59), max shifts/week 110, max hours/week 99, days off 10 |
| Unfilled reasons | overlap 114, max hours/week 78, max consecutive days 68, rest gap 63 |

The soft overruns are where PATH can win: coverage is near full, and most of the objective lives in the
flexible rules, fairness and continuity terms.
