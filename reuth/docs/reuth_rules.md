# Reuth rehab scheduling — the rules, as the code implements them

Read from the code on 2026-10-29. Sources:

| Part | Repo @ commit | Files |
|---|---|---|
| Solver (CP-SAT engine, generic) | `svc-algo-optimizations` @ `83f41f9` (main, 2026-10-28) | `rehabilitation_allocation/rehab_cpsat/` |
| Reuth site rules (how Reuth data becomes solver input) | `svc-rehab-bff` @ `a61ad90` (2026-10-25) | `app/services/algo_input_transformation/reuth_*.py`, `algo_input_service.py` |
| Client specs, Jira, unconfirmed rules | Nitzan's map | `docs/reuth_bl_rules_map.md` |

**Caveat:** the BFF copy predates `svc-rehab-bff#530` (AL-1278, merged 2026-10-28), which changes how
Reuth co-led groups and joints are ranked. Section 6 describes it from the PR titles and the solver side.

The engine is generic: it knows nothing about Reuth. Every Reuth rule reaches it as input data built by the
BFF. Some values are not in code at all: same-day relations are configured per site in the BFF database
(`session_relations`), and treatment needs, mandatory providers and main/sub providers come from Reuth via
the ETL.

---

## 1. The problem

Build one **week's** treatment schedule for one **site** (`ramat-gan`, `tel-aviv`, `tel-aviv-trauma`).

| Item | Value | Where |
|---|---|---|
| Week | Sunday–Thursday, **5 working days** | `REUTH_TOTAL_DAYS = 5` |
| Time grid | **15-minute** steps; availability edges rounded outward | `SOLVER_GRANULARITY_MINUTES = 15` |
| Default session length | 45 min (gym 30 min) | `DEFAULT_DURATION_MINUTES`, `GYM_DURATION_HOURS` |
| Solver time | from BFF settings; capped by `MAX_REHAB_SOLVER_TIME` (prod runs use 7200 s) | `settings.max_solver_time_seconds` |
| Engine | CP-SAT unless the input says `hexaly` | `settings.solver_engine` |

**Entities:** patients (availability, weekly treatment needs per code, main/sub providers), providers
(therapists: allowed codes, availability, admin meetings, capacities), group sessions (templates with a
fixed slot and min/max patients), equipment resources.

**Decision:** for each possible session (patient × code × day × slot): whether it happens, its start and
length, and which provider gives it.

### How treatment needs become weekly demand

| Reuth frequency | Sessions per week |
|---|---|
| `daily` | number of days the patient is available |
| `twice_weekly` | 2 |
| `weekly`, `biweekly`, `triweekly`, `monthly`, `onetime` | 1 |
| Gym codes (`RT00026`, `RT00018`) | one per available day |

Group-session codes `RT00070`, `HA00123`, `HA00250`, `RT00083`, `RT00071` are skipped (not scheduled).

---

## 2. Hard rules (never broken)

### Patient

| Rule | Reuth value |
|---|---|
| A patient does one thing at a time; sessions sit inside the patient's availability | — |
| Max sessions per patient per day | **5** (hard; counts individual, group and equipment sessions) |
| Max idle gap between two consecutive sessions in a day | **30 min** |
| Same-day exclusions (`not_with`): two codes can't be on the same patient-day | see §2.4 |
| Same-day dependencies (`require` / `after_other`), if configured for the site | from the site's `session_relations` in the DB |

### Provider

| Rule | Detail |
|---|---|
| One provider per individual session, chosen from the eligible pool | eligible = active at the site and the code is in the provider's allowed codes |
| **Mandatory provider** set by Reuth on the need → only that provider may give it | exclusive; if none is active, the demand is dropped |
| No double-booking; only inside availability minus admin meetings | — |
| Psychology sessions: **+15 min** buffer after, on the provider's calendar | `REUTH_PSYCH_PROVIDER_GAP_AFTER_MINUTES` |
| Weekly / daily session caps | only if the provider record declares them |

### Joint sessions (2+ mandatory providers on one need)

- **Every** listed provider must attend; never half-staffed.
- If any of them is not active at the site, the joint is dropped for that patient.
- Same-day exclusions are derived from the attendees' disciplines, so a joint with no OT attendee does not
  block OT that day.

### Group sessions

- Fixed slot; between `min_patients` and `max_patients` attend, or none.
- One linked provider leads it; with 2+ linked providers, all must attend (roster).
- **Pool-led / co-led groups (AL-1278):** when the group has a pool instead of a roster, the solver picks
  **one free leader** and the other pool members may **join as optional** providers if free. Each
  provider's calendar and capacity is charged for leading or joining.
- A patient who excludes a provider cannot have that provider join their group seat.

### Equipment

| Resource | Codes | Concurrent capacity | Needs a therapist? |
|---|---|---|---|
| Gym | `RT00026` gym, `RT00018` gym-tech group | **15** | no |
| Anti-gravity | `RT00014` | 15 | no |
| Balance tutor | `RT00015` | 15 | no |

### 2.4 Same-day exclusions (hard)

A code forbids the rest of its own discipline group on the same patient-day:

| Group | Codes |
|---|---|
| Medical (doctors + nurses) | `RT00031`, `RT00032`, `RT00112`, `RT00120`, `RT01104`, `RT00104` |
| OT individual | `RT00091`, `RT00075C`, `RT0000091`, `RT00118`, `RT000402` |
| Psychology | `RT00127`, `RT00128`, `RT00075B`, `RT00186`, `RT01186`, `P000090`, `RT00049` |
| Social work | `RT00088`, `RT00089`, `RT00989` |
| Physio individual | `RT00011`, `RT00011 30Min`, `RT00075A`, `RT00090` biofeedback, `RT00196` pelvic floor |

Plus:
- Physio **groups** (`P0000381`–`P0000384`) and regular/short physio exclude each other.
- Speech never forbids itself.
- OT individual + OT group on the same day **is allowed** (AL-394, based on Reuth's real schedules).

---

## 3. Goals and the order they are optimized in

The solver works **lexicographically**: each tier is optimized and then locked before the next one. The
remaining time goes to a weighted sum.

| Tier | Goal | Source |
|---|---|---|
| 1 | **Groups are held** (each tiered group runs with ≥ 1 attendee) | group priority 1 |
| 2 | **Joint sessions** are scheduled | joint priority 2 |
| 3 | **Optional attendees** join joints | presolve phase `optional_attendance` |
| 4 | **Billable days** (patient-days with ≥ 3 sessions) are maximized | presolve phase `billable_days` |
| final | Weighted sum below | `ObjectiveWeights` |

If a tier can't be proven optimal in its share of the time, the solver keeps the best value found and moves
on. The billable tier gets a capped share of the budget.

### Weighted objective (minimize)

| Term | Weight | Meaning |
|---|--:|---|
| Unfulfilled session | **40 × priority multiplier** | each needed session not scheduled |
| Priority multiplier | **1.5** for groups and for needs with a mandatory provider (**1.0** at `tel-aviv-trauma`) | |
| Non-billable patient-day | **100** | a used day with < 3 sessions |
| Provider: secondary | **8** | the patient's sub provider instead of the main one |
| Provider: other | **20** | anyone else qualified (main = 0) |
| Optional attendee absent | 40 × 1.5 = 60 | an optional provider who could have joined didn't |
| Gap deviation | 1 per 15-min step | distance from the ideal gap of **15 min** |
| Shorter duration | 2 per step | below the longest allowed length |
| Gym not last in the day | 2 | gym codes prefer the end of the day |
| Discouraged same-day pair (`prefer_not_with`) | 1 | tie-breaker only; see below |

Main and sub providers only count if their discipline matches the treatment.

**Discouraged same-day pairs (soft):** biofeedback with physio groups; any two OT codes (individual,
group, or gym-tech); any two physio codes; any two speech codes.

---

## 4. Reuth constants in one place

| Constant | Value |
|---|---|
| Working days | 5 (Sun–Thu) |
| Time step | 15 min |
| Max sessions / patient / day | 5 |
| Ideal gap | 15 min (soft) |
| Max gap | 30 min (hard) |
| Psych provider buffer | 15 min after |
| Equipment capacity (gym, anti-gravity, balance) | 15 each |
| Billable day | ≥ 3 sessions |
| Group / mandatory priority multiplier | 1.5 (trauma unit: mandatory 1.0) |
| Presolve phases | optional attendance (3), billable days (4) |
| Patient rest breaks | not set (`rest_specification = None`) |

---

## 5. What a run's output reports

`output.json` returns the scheduled sessions plus `objective` (`objective_value`, `total_unfulfilled`),
`optimization_metadata` (`wall_time`, `best_bound`, `optimality_gap`) and `stats`. The violation counters
are `mandatory_violations`, `not_with_violations`, `prefer_not_with`, `group_capacity_violations`,
`weekly_capacity_violations`, `max_treatments_with_gym_violations`, `provider_overlap_violations`,
`admin_meeting_overlap_violations` and `provider_time_window_violations`. `schedule_quality` holds the KPIs.

An infeasible or rejected input returns `{status: INFEASIBLE, violated_constraints: [...]}`. Rejected inputs
are marked with an `input_error:` prefix.

---

## 6. Recent changes (Oct 28)

- **AL-1278: co-led groups.** A co-led group runs with any free leader from its pool; the other leaders join
  as optional. Reuth ranks co-led groups **before joints**. The ranking lives in `svc-rehab-bff#530` and
  `svc-rehab-etl#290`, which our BFF copy doesn't include.
  - Solver side: `svc-algo-optimizations#645`, included in `83f41f9`. It adds the
    `group_optional_providers` presolve phase and pool-led leader blockers.
  - Proven on dev with the trauma weeks (`rehab-proof.yml`, svc-e2e#62).
- AL-1277 / #644 and #640 are staff-rostering changes, not rehab.

---

## 7. Rules not in the code, unconfirmed, or conflicting

From Nitzan's map (`reuth_bl_rules_map.md` §4):

| Rule | Status |
|---|---|
| No wound care as a 3rd treatment without PT/OT (VP Ops email, Aug 12) | **not in code, no ticket** |
| Group size 4–6, configurable (email, Jul 22) | no ticket |
| PSYCH 15-min provider buffer | in code, **never confirmed by Reuth** |
| Gym max 15 concurrent | in code, no customer source |
| Max 2 PT per day (via `not_with`) | from Slack, not in the client spec |
| Daily cap | spec 3 (4 with speech) → AL-520 says 5 → Reuth email Oct 14 says "3–5"; **code uses 5** |

Points to check against the code:
- Jira AL-515 (rest break). The Reuth transformer sends no patient rest break; only the 30-min max gap
  bounds idle time.
- `MODEL.md` in the repo was last verified on Aug 2. It doesn't describe the configured presolve phases or
  pool-led groups.
- The legacy `mandatory_unfulfilled = 60` weight applies only if an input's `objectives` names it; Reuth
  uses the 40 × multiplier rule.
