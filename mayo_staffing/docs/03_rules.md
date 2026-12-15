# 03 · Rules

The requirement list is the Notion page "Staffing Mayo Requirements Support (Final)". The table below is the
"Constraints vs Notion" sheet of `UKG_24w_algo_input.xlsx`: each requirement, whether this run has it, how the Gen2
input encodes it, and where the value came from (UKG/WFI, Yonatan's PoC, Notion, app default).

## Global rule values in the input

| Rule | Value |
|---|---|
| `max_hours_per_week` | 40, strict (per-person `max_hours` = FTE × 40 paid hours) |
| `hours_carry_over` | 0.2: week cap = FTE × 1.2, two-week cap = FTE × 2 |
| `max_consecutive_days` | 5 strict; 3 for both 12h policy groups |
| `max_shifts_per_cycle` | 5 flexible; 3 (`group-12h-0.9`), 2 (`group-12h-0.6`) |
| `min_days_off_per_cycle` | 2 flexible |
| `max_consecutive_per_type` | night 2 |
| `fairness_per_type` | 12Hr Weekends ≤ 1 / 28 d; on-call 3.5h ≤ 7 / 14 d; on-call 12h ≤ 2 / 14 d; Fri AM 12h ≤ 1 / 14 d (all soft); per-person Blue weekend ≤ 2 / 28 d for 35 Blue techs |
| `fairness_mode` | allow_partial |
| Cycle | 7 days, starting Wednesday, anchored 2026-02-25 |
| `no_improve_stop_seconds` | 60 |
| Rest | `min_gap_hours` per shift: 11.5 after 12h, 10 after others, 0 for on-call; `rest_period_exempt` on 211 on-call shifts |
| Overlap | allowed only for the 48 weekend 12h on-call shifts |
| Capacity exempt | on-call does not count toward hours, days or shifts |

## Requirements vs this run

| Kind | Requirement | In run | How the input sets it | Details | Source |
|---|---|---|---|---|---|
| Constraint | Techs only work shifts with their durations | Partly | possible_durations per person | 130 of 132 have lengths, from WFI #73 (rotation / worked shifts / skill); the rest are not on the CT Tech List | UKG (WFI #73) |
| Constraint | Techs only work shifts they are skilled for / certain sites | Yes | staff_demand skills (mode any/all) + staff skills | 6664 of 7360 shifts need a scanner skill (WFI seats). Sites are encoded in the skills (one site id). Skills purely from WFI: RIS/4N RIS needs 4N+RIS but 3 RIS techs hold only RIS, so their UKG pins there are downgraded | UKG/WFI |
| Constraint | At most X hours per week (FTE) | Yes | max_hours per person (FTE x 40, paid hours) | 6 people made flexible because their own UKG pins/PTO exceed it | UKG FTE |
| Constraint | Default rest after specific-duration shifts | Yes | min_gap_hours per shift | 11.5h after 12h shifts, 10h after others, 0 for on-call (PoC values) | PoC |
| Constraint | Some shifts fully exempt from rest | Yes | rest_period_exempt | 3.5h and weekend 12h on-call | UKG + PoC |
| Constraint | Group rest overrides (Day 0.5h / Night 1.5h after 10h) | No | - | Not in this input (no day/night groups from UKG) | - |
| Constraint | 12h techs max 3 consecutive days | Yes | policy group max_consecutive_days=3; global 5 strict | 0 people flexible due to their own UKG pins | Notion + app default |
| Constraint | Linked shifts: 3.5h on-call whole week / Sat+Sun 12h on-call / same scanner all week | Partly | linked_shift_groups REQUIRED | 236 UKG pattern links (call weeks, weekend pairs, multi-day patterns); same-scanner-all-week only where UKG links the days | UKG |
| Constraint | No shifts during PTO | Yes | pto (APPROVED) | 12 people, 43 periods | UKG |
| Constraint | No shifts on forbidden weekdays / unavailability | Yes | availability (dated windows) | All 132 people get dated availability from UKG (unavailability + set days off) | UKG |
| Constraint | On-call doesn't count towards hours / days / shifts | Yes | capacity_exempt | 3.5h on-call and weekend-morning 12h on-call | UKG + PoC |
| Constraint | No regular shift + 3.5h on-call at the same time; regular + 12h on-call allowed | Yes | overlap.allowed | 48 weekend 12h on-call shifts may overlap a regular shift; everything else may not | PoC (WFI sends no overlap flag) |
| Constraint | 8&10 techs: only 8h or only 10h per pay week | Yes | shift_group_dependencies FORBIDDEN per pay week | group-8-10 | PoC (split per Wed-Tue week) |
| Constraint | 12h weekend block -> no weekday shifts that pay week | Yes | shift_group_dependencies FORBIDDEN per pay week |  | PoC (split per Wed-Tue week) |
| Constraint | 12h techs work exactly their FTE weekly (floor) | Yes | min_capacity_hours = FTE hours, 7-day cycle, rule_strictness flexible | 44 12h techs; set in the overlay the way BFF #343 (still open) would | Notion page / #343 logic |
| Constraint | At most 2 nights in a row | Yes | max_consecutive_per_type night=2 | 4 people raised to their own UKG pinned run | PoC |
| Constraint | Max 5 shifts/week; 12h 0.9 FTE = 3, 0.6 FTE = 2 | Yes | max_shifts_per_cycle + group overrides | 2 people flexible due to own UKG pins | PoC |
| Constraint | At least 2 days off per week | Yes | min_days_off_per_cycle=2 (flexible) |  | App default |
| Constraint | 12h: no AM shift followed by PM shift next day | Yes | linked_shift_groups FORBIDDEN | 4287 day/night pairs | PoC |
| Constraint | Holiday shifts filled by specific providers | Yes | mandatory_staff (UKG pins, reason=holiday) |  | UKG |
| Constraint | Latest start time per provider | No | - | Only approximated by availability where UKG has it | - |
| Constraint | Max hours per 2 weeks, balanced across weeks | Yes | hours_carry_over=0.2 | Week cap = FTE x 1.2, 2-week cap = FTE x 2 (off for relaxed people) | PoC |
| Constraint | Providers do specific rotations | Yes | mandatory_staff (UKG pins, reason=rotation) | 1185 mandatory pins in total | UKG |
| Objective | 12Hr weekend at most 1 per 28 days | Yes | fairness_per_type 12Hr Weekends | {"value": 1, "hard_constraint": false} | PoC |
| Objective | 3.5h on-call at most once per 14 days (7 evenings); 12h on-call once per 14 days (2 shifts) | Yes | fairness_per_type on_call_3.5h / on_call_12h | soft | PoC |
| Objective | Friday-morning 12h at most 1 per tech per 14 days | Yes | fairness_per_type fri_am_12h | soft | PoC |
| Objective | Blue techs: no second weekend for 4 weeks | Yes | per-person fairness_per_type blue_weekend | 35 Blue techs (blue font in Yonatan's Original Skills.xlsx): at most 2 Sat/Sun shifts per 28 days, soft | PoC Excel |
| Objective | 12h techs prefer many days in a row | Partly | prefer_consecutive_days_labels | Weekend/weekday labels as in PoC | PoC |
| Objective | Same shift pattern (scanner+hours) all week | Yes | prefer_block_continuity=consistent | 46 people | PoC |
| Objective | 10h first, then Floor Lead / lead scanner, then rest | Yes | shift priority | P1: 1401, P2: 2108, P3: 3851 | UKG template |
| Objective | Fairness rotation across patterns (Scheduling Workflows) | Partly | fairness_per_type | Only the 4 tagged shift types above | PoC |
| Unsupported | 8&10 techs at least FTE x 40h per 14-day period | No | - | No min floor in this run | - |
| Unsupported | 8&10 on full-week PTO works neither adjacent weekend | No | - |  | - |
| Unsupported | Extra shifts above FTE only Mon-Fri, spread evenly | No | - |  | - |
| Unsupported | Weekly soft rules count Wed-Tue pay weeks | Yes | cycle_start_day=2 (Wed), cycle_anchor_date=2026-02-25 |  | PoC |
| Unsupported | Avoid Monday + Friday same week (12h) | Yes | shift_group_dependencies UNPREFERRED per pay week |  | PoC (split per Wed-Tue week) |
| Unsupported | Same scanner and same start time, weighted separately | No | continuity_keys | Not set | - |
| Unsupported | Preferred unavailability | No | - |  | - |
| Unsupported | Pending PTO | No | pto status | UKG sends only APPROVED PTO | - |
