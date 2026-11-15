# Reuth & BL rehab optimization — where the rules and objectives live

Source: Nitzan Palgi, Slack DM 2026-10-25 (file `reuth_bl_rules_map.md`). Copied verbatim.

Snapshot 2026-10-25. Engine = **CP-SAT** (production default; Hexaly is legacy, ignore it).

ALGO = https://github.com/Greatmix-AI/svc-algo-optimizations/blob/main/rehabilitation_allocation
BFF  = https://github.com/Greatmix-AI/svc-rehab-bff/blob/main/app

## 1. Code (source of truth for what actually runs)

The CP-SAT engine is generic. Site rules arrive as **input data**: Reuth's from the BFF, BL's from the BL converter.

| What | Where |
|---|---|
| Engine dispatch (unset ⇒ CP-SAT) | `ALGO/rehabilitation_optimization_handler.py` (`run_rehab_model_handler`) |
| CP-SAT solve sequence (presolve tiers → weighted minimize) | `ALGO/rehab_cpsat/handler.py` |
| Hard constraints: patient day, gaps, caps, not_with, lunch, preferred days | `ALGO/rehab_cpsat/model/scheduling.py` |
| Hard constraints: providers, joint attendees, capacity, buffers | `ALGO/rehab_cpsat/model/providers.py` |
| Equipment/gym concurrency · groups · must_schedule | `ALGO/rehab_cpsat/model/{equipment,groups,pinned_sessions}.py` |
| Candidate filters + eligibility | `ALGO/rehab_cpsat/candidates.py`, `_feasibility.py`, `_provider_build.py` |
| **Objectives**: priority tiers + weights (`ObjectiveWeights`) | `ALGO/rehab_cpsat/model/objective.py`, `configured_presolve.py`, `billable_presolve.py`, `billable.py` |
| **Reuth site rules** (5/day cap, gaps 15/30, PSYCH +15 buffer, gym 15, gym-last, same-day relations) | `BFF/services/algo_input_transformation/reuth_constants.py`, `reuth_policy.py` |
| **Reuth** eligibility, joint, priority tiers (groups=1, joint=2, ×1.5 mandatory) | `BFF/services/algo_input_transformation/reuth_transformers.py`, `algo_input_service.py` |
| **BL site rules** (6/day, gap 30, partial-day ≤1, unstaffed ≤2, lunch, daily goal, provider policy, groups) | `ALGO/rehab_model/Loewenstein/converter.py`, `ALGO/rehab_kpi/loewenstein/constants.py` |
| BL runner (offline only, no prod pipeline yet) | `python -m rehabilitation_allocation.scripts.run_bl_cpsat --data-dir <csv dir> --time 300` |

**Objective order (Reuth):** groups held → joint sessions → optional attendance → billable-day floor → weighted sum (unfulfilled 40×mult, non-billable day 100, provider sub 8 / other 20, gap deviation, gym-not-last, …).
**Objective order (BL):** closed groups held → billable-day floor → weighted sum + daily-goal penalty.

In-repo docs: `ALGO/rehab_cpsat/MODEL.md` is the best overview. It is partly stale: verify against the code. `Reuth/ARCHITECTURE.md`, `Reuth/objectives/README.md` and `Loewenstein/LOEWENSTEIN_PROJECT_SPEC.md` describe **Hexaly** and are stale.

## 2. Notion (client specs + decisions)

| Page | Site |
|---|---|
| [Constraints Document — Reut (EN)](https://app.notion.com/p/3903e1f1817181c4833fcd8b6f5bf419) / [Hebrew original](https://app.notion.com/p/3903e1f1817181ae832bf19c51be9e0a) | Reuth |
| [Constraints Document — Beit Loewenstein (EN)](https://app.notion.com/p/3943e1f1817181b287f9d6ed88439f03) / [Hebrew original](https://app.notion.com/p/3943e1f1817181d48ecada251fdf690c) | BL |
| [Beit Loewenstein Implementation](https://app.notion.com/p/3943e1f18171815cbf8cea952c655f5f) — calibration decisions + open Qs | BL |
| [Trauma Day Unit — Implementation Plan](https://app.notion.com/p/3f73e1f18171814bbb3fc600d08cbd7a) — trauma/TMS rules | Reuth TA trauma |
| [Reuth Metrics and Dashboard](https://app.notion.com/p/3a53e1f1817180d8b2c9dbbbec39abb1) — 11 KPI targets (effectively the objectives) | Reuth |
| [Schedule Q&A scenarios](https://app.notion.com/p/3d33e1f18171810486d8f6a53bbed394) — joint blocks sector, PSYCH 15 min, billing day | Reuth |
| [Reuth Support Requests Catalog](https://app.notion.com/p/3cd3e1f1817181238269cde7ddf56d12) — 77 email requests, some are new rules | Reuth |

## 3. Jira (AL board) — most post-spec rule changes live only here

- **Reuth:** AL-703 (billable = ≥3 of any type), AL-515 (rest break), AL-517 / AL-1154 (group > joint > mandatory), AL-520 (5/day cap), AL-653 / AL-762 (group/joint block same-sector individual), AL-445 (biofeedback), AL-267 / AL-1219 (biweekly/monthly), AL-1220 / AL-1221 (main-provider resolution), AL-1157 (missing main → 400), AL-1156–1159 / AL-1229 (trauma).
- **BL:** AL-679/697 (6/day), AL-488 / AL-584 (preferred days), AL-699 (≤1 partial day), AL-701 / AL-682 (self-work), AL-487 (no substitute doctor/SW/psych), AL-768/789/812 (new admissions), AL-1174/1178 (TreatmentType 0–5), AL-1184 (2 categories/day), AL-1212 (therapist daily cap), AL-1215/1216 (group caps), AL-1233, AL-1253–1258 (shortening, lunch, gym/pool prep).

## 4. Rules found outside GitHub + Notion specs (Slack/email only, or unconfirmed)

| Rule | Source | Status |
|---|---|---|
| Reuth: no wound care as 3rd treatment without PT/OT | Reuth VP Ops email 2026-08-12 (in Support Catalog) | **No ticket, not in code** |
| Reuth: group size 4–6, configurable | Inbal email 2026-07-22 (Support Catalog) | **No ticket** |
| Reuth: PSYCH 15-min provider buffer | Q&A page + code | **Never confirmed by client** |
| Reuth: gym max 15 concurrent | Slack 2026-07-17 + code | No customer source |
| Reuth: max 2 PT/day (via not_with) | Slack 2026-07-08 | Not in client spec |
| BL: 1–2 self-training sessions/day | AL-680 | To Do |
| BL: 2 individual distinct-category/day — hard or soft? | AL-1184 | Pending client |

**Conflicting values (latest wins):**
- **Reuth daily cap:** spec says 3 (4 with speech) → AL-520 says 5 hard → Reuth email 2026-10-14 says "3–5". The code uses 5.
- **BL lunch:** 30 min → **15 min** within 12:00–13:15 (AL-1254).
- **BL same-sector/day:** the implementation page says hard; the spec says no such rule.
