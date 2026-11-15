# PATH for Reuth rehab scheduling: setup, model, bound and results

Week of 28 Oct 2026, Ramat Gan site. Study run on the Bar-Ilan servers energy2 and energy1, 29–31 Oct 2026.
All objective values are the production objective of Opmed's Reuth model; **lower is better**.

---

## 1. Summary

| | Value |
|---|---|
| Production run (16 cores, 2 h) | **4080** |
| Best schedule found (PATH, 256 cores, seed 1) | **3929** |
| Lower bound (PATH column generation, with production's tier locks) | **3871.67**, so every schedule scores at least **3872** |
| Gap of the best schedule to the bound | **1.46%** |
| Best lower bound CP-SAT itself proves (any run) | 3544 |

- **PATH beats CP-SAT alone at every core count** tested (16, 32, 64, 128, 256), using the same production model and the same 2-hour budget.
- **At 16 cores** (production hardware), PATH ends at 3943 and CP-SAT alone at 4025.
- **At 256 cores, over 3 seeds,** PATH's median is 3934 (range 3929–3942) and CP-SAT's is 3969 (range 3959–4028). PATH's worst seed beats CP-SAT's best.
- **Speed:** from 32 cores up, PATH passes 3978 within 3–10 minutes. CP-SAT alone takes 59–102 minutes, or never gets there.
- **Production check:** all 14 final schedules were re-solved in a fresh production model and written by production's own response builder. Every one is feasible, matches its objective, and has zero violations on every violation counter.
- **The new bound:** PATH's lower bound (column generation with exact pricing) proves the best schedule is within 1.5% of optimal. CP-SAT's own bound only shows about 10%.

![Objective over time](figures/objective_over_time.png)

---

## 2. The problem

Reuth is a rehabilitation hospital. Each week, for one site, the scheduler builds a **5-day (Sunday–Thursday) treatment
timetable on a 15-minute grid**: which treatment sessions each patient gets, on which day, at what time, for how long, and with which therapist(s).

### 2.1 Input (`input.json`, a `RehabilitationInput`)
- **Patients:**
  - availability per day;
  - weekly treatment needs per treatment code, with frequency (daily, twice weekly, weekly…), turned into a weekly demand target;
  - main and secondary ("sub") therapists;
  - mandatory therapists, if any;
  - therapists the patient excludes.
- **Therapists (providers):**
  - the treatment codes each may give;
  - availability per day, minus admin meetings;
  - rest-break shifts (a break of fixed length to be placed inside a window);
  - weekly capacity, where declared.
- **Group sessions:** fixed slot, leader(s), minimum and maximum number of patients.
- **Joint sessions:** a need with 2+ mandatory therapists, all of whom must attend.
- **Equipment resources:** gym, anti-gravity treadmill and balance tutor, each with a concurrent capacity.
- **Same-day relations:**
  - hard exclusions ("not with");
  - soft discouraged pairs ("prefer not with").

The BFF converts Reuth's data into this solver input; the solver itself is generic.

### 2.2 Output (`output.json`, a `RehabilitationResponse`)
- The scheduled sessions: patient list, provider list, start time, length, treatment code.
- Objective value and number of unfulfilled sessions.
- Optimisation metadata.
- Production's stats block: violation counters, schedule-quality KPIs, workload, group occupancy, KPI reports.

### 2.3 Hard rules (never broken)

| Area | Rule |
|---|---|
| Patient | One thing at a time; only inside availability; **≤ 5 sessions per day**; **max idle gap 30 min** between consecutive sessions; same-day exclusions by discipline (medical, individual OT, psychology, social work, individual physio; physio groups vs physio); weekly demand ≤ target |
| Therapist | Only eligible therapists (skill ∩ active ∩ whitelist); mandatory therapist is exclusive; no double booking; only inside availability minus admin meetings; **psychology +15 min buffer** after; weekly / daily caps where declared; rest-break shifts placed inside their windows |
| Joint sessions | Every listed therapist attends, never half-staffed |
| Groups | Fixed slot; held with between min and max patients, or not at all; leader roster or one leader from a pool, plus optional co-leaders |
| Equipment | Gym, anti-gravity and balance tutor: **15 concurrent** each |

### 2.4 Objective: lexicographic, then weighted
Production first optimises and locks these tiers in order:

| Tier | Goal | On this week |
|---|---|---|
| 1 | Priority groups are held | objective 0 (all held), proven |
| 2 | Joint sessions are scheduled | objective 0 (all scheduled), proven |
| (3) | Optional attendees join joints | not configured for this site/week |
| 4 | Billable days (patient-days with ≥ 3 sessions) | floor **137** of 138, proven |

With the tiers locked, production then **minimises** the weighted sum:

| Term | Weight |
|---|--:|
| Unfulfilled session | 40 × priority multiplier (1.5 for groups and mandatory-provider needs; 1.0 at the trauma unit) |
| Non-billable patient-day (< 3 sessions) | 100 |
| Therapist: secondary instead of main | 8 |
| Therapist: other qualified, not main/secondary | 20 |
| Optional attendee absent | 60 |
| Gap deviation from the ideal 15 min | 1 per step |
| Shorter than the longest allowed duration | 2 per step |
| Gym not last in the day | 2 |
| Discouraged same-day pair | 1 |

A full write-up of the rules, with their source files, is in `docs/reuth_rules.md`.

### 2.5 The instance used (28 Oct 2026, Ramat Gan)

| Item | Value |
|---|--:|
| Patients | 55 |
| Therapists | 34 (24 with rest-break shifts) |
| Patient-days | 138 |
| Candidate sessions | 711 (3–8 per patient-day) |
| Group candidates | 14 (6 group instances, minimum 2 patients) |
| Joint-session candidates | 3 |
| Production model build | 0.1 s |

Source: production's own historical run `opmed-history-reports-prod-il/historical_runs/reut-users/service_reut-users/_rehabilitation/2026-10-28T08-46-19-231574`, with input and output.

---

## 3. Opmed's model used

- **Repository:** `svc-algo-optimizations`, branch `main` at commit **`83f41f9`** (28 Oct 2026, includes AL-1278 co-led groups, #645).
- **Engine:** `rehabilitation_allocation/rehab_cpsat/` (CP-SAT, OR-tools 9.15), entry point `handler.build_and_solve`:
  - the candidate model: `build_scheduling_model`;
  - the solver model: `build_solver_model`;
  - the lexicographic presolve: `_run_initial_presolve`, i.e. `run_configured_presolve`;
  - then the final weighted phase.
- **Docker image `reuth-algo:83f41f9`:** built on energy2 as a mirror of the repository's own Dockerfile (Python 3.14):
  - public dependencies are the exact `uv.lock` pins;
  - Opmed's private packages are installed from GitHub at the locked tags: models 7.6.1, service-utils 1.6.1, opmed-utils 1.4.6, logging-utils 1.1.2.
  - Files: `code/Dockerfile`, `code/requirements-public.txt`.
- **Reuth site rules:** `svc-rehab-bff` at `a61ad90` (25 Oct 2026). This copy predates `svc-rehab-bff#530`, which changes the ranking of co-led groups. The solver-side support for that is in `83f41f9`.
- **What the experiments call:**
  - PATH and the CP-SAT baseline both call the production functions directly: the same candidate model, the same constraints, the same tiers, the same objective.
  - Every reported schedule is re-solved in a fresh production model.
  - Production's `results.build_rehab_response` writes its `output.json`.

---

## 4. How PATH models the problem

### 4.1 Pathways (the nodes)
A **pathway** p is one complete plan for one **patient-day** k = (patient, day): for every candidate session of that patient on that day, whether it happens and, if so, its start step, length, delivering therapist, and which joint attendees come.

**Exact value Z(p).** Each patient-day has a production sub-model: production's `build_solver_model` on only that patient-day's candidates, with rest-break shifts removed and group minimums relaxed to 1. These are cross-patient matters that the hypergraph handles.

Z(p) = (sub-model objective with nothing scheduled) − (sub-model objective with p fixed).

Every term of production's weighted objective is per patient-day, so for any full schedule

  **production objective = E − Σ_k Z(p_k)**

where E is the objective of the empty schedule. This identity was verified as an exact match on every schedule checked.

Each pathway also records the resources it uses, which become its **hyperedges**:
- busy therapist steps (i, t), including psychology buffers and joint attendees;
- equipment use per step;
- weekly demand per demand key;
- sessions per therapist (load);
- group seats;
- tier fulfilment weight;
- whether the day is billable.

### 4.2 The hypergraph master (CP-SAT)
For a region R of patient-days (one day, two adjacent days, or the whole week), with everything outside R fixed at the incumbent:

```
max  Σ_p round(Z(p)) x_p                                    (equivalently, min production objective)
s.t. Σ_{p ∈ P_k} x_p = 1                       ∀ k ∈ R     one pathway per patient-day (the empty pathway is always allowed)
     Σ_p [ (i,t) ∈ occ(p) ] x_p + Σ_g [ (i,t) ∈ lead(g) ] y_g + Σ_q [ (i,t) ∈ q ] q ≤ 1     ∀ therapist i, step t
     Σ_p eq_{r,t}(p) x_p ≤ cap_r − group-window use_{r,t} − fixed use      ∀ resource r, step t
     Σ_p dem_d(p) x_p ≤ target_d − fixed                                   ∀ weekly demand key d
     Σ_p load_i(p) x_p ≤ max_capacity_i − fixed                            ∀ therapist with a weekly cap
     x_p ≤ y_g  for p seated in g;   min_g y_g ≤ Σ seats ≤ max_g y_g;   y_g ≤ Σ seats            ∀ group g inside R
     Σ q = 1 over the feasible placements of each rest-break shift                             (shifts on R's days)
     Σ tier(p) x_p ≥ incumbent tier;  Σ billable(p) x_p ≥ incumbent billable days;  y_g = 1 for held priority groups
```

Group leaders are nodes y_g that occupy their therapists' time while the group runs. Rest breaks are placement nodes q.

The **tier locks** reproduce production's lexicographic order. The master is solved by CP-SAT (linearization level 2) with the incumbent as a hint.

### 4.3 Where pathways come from
All sources run at the same time and feed one pathway pool, about 80,000 pathways per 2-hour run.

1. **CP-SAT threads.** K copies of production's own weighted phase, after production's tiers, with different seeds.
   - Every improving solution is split into its 138 pathways and added to the pool.
   - A thread that is behind the best known schedule and has not improved for 120 s is restarted, at most every 300 s, with a hint. Even-numbered threads restart from the best schedule, odd-numbered ones from another elite schedule.
2. **Generators per patient-day.** Each round, for every patient-day, production's sub-model is solved under 12 random restrictions:
   - *fit:* therapist time used by everyone else is blocked;
   - *relax:* part of that blocked time is released;
   - *ban:* one of its therapists is removed;
   - *drop:* one of its sessions is forced out.

   Every generated pathway is feasible for its patient-day by construction.
3. **Pricing (column generation).** A background thread keeps the master's LP relaxation over the whole pool (GLOP) and reads its dual prices. It then solves each patient-day's pricing problem exactly (§5). Pathways with positive reduced cost join the pool. The same thread reports the running lower bound.
4. **Adaptive large-neighbourhood search (ALNS) with simulated annealing.** Several walkers work on the **full production model** (after the tiers).
   - Each move frees one neighbourhood of patient-days, fixes everything else to the walker's current schedule, and repairs the freed part with CP-SAT in 10 s.
   - Neighbourhoods:
     - therapist-day (everyone a therapist sees that day);
     - related (patient-days linked through shared therapists on a day);
     - time window (2 hours on one day);
     - group (a group and its seats);
     - patients (whole weeks of random patients);
     - random.
   - Neighbourhood size adapts between 6 and 60 patient-days, starting at 20.
   - The choice of neighbourhood adapts to past success: weights get scores 4 for a new best, 2 for an improvement, 1 for accepted, 0.1 for rejected.
   - Acceptance is simulated annealing: a worse schedule is accepted with probability exp(−Δ/T), with T falling geometrically from 30 to 1 over the run. This is the noise that lets the search leave plateaus.
   - Repairs are full production solutions, so accepted schedules and their pathways go straight to the pool.

### 4.4 The PATH loop
Each round:
1. **Harvest** the CP-SAT, ALNS and pricing outputs.
2. **Generate** pathways for all 138 patient-days in parallel.
3. **Masters in parallel:** 9 regions, each solved by CP-SAT for 10 s:
   - the 5 single days;
   - the 4 adjacent day pairs, which can move work between days and so handle the weekly demand and capacity hyperedges.

   Three random regions per round use **noisy** pathway values (Z × (1 + 0.05·N(0,1))), for diversity. Any choice they return is accepted only on its true value.
4. **Crossover master.** A whole-week master whose options are the pathways of three elite schedules: one as the base, plus the other two. It recombines good days from different schedules.
5. **Merge.** Improving region results are merged greedily, best first.
   - Every merge of two or more regions is **re-solved in the production model**, and kept only if its objective matches exactly.
   - Every 300 s a single-master improvement is also checked this way. A mismatch would stop the run; it never happened.
6. **Elites and restarts.**
   - The 8 best distinct schedules are kept as elites.
   - Stalled CP-SAT threads restart from them.
   - After 10 minutes without a new best, PATH continues from another elite.

At the end, the best schedule from any source is re-solved in a fresh production model and written as production's `output.json` (§7.4).

### 4.5 How the cores are split (`--cores C`)

| C | CP-SAT threads × workers | ALNS walkers × workers | Pricing processes | Generator processes | Workers per master |
|--:|---|---|--:|--:|--:|
| 16 | 1 × 6 | 1 × 2 | 1 | 5 | 1 |
| 32 | 1 × 12 | 1 × 4 | 1 | 13 | 1 |
| 64 | 1 × 24 | 2 × 4 | 2 | 28 | 3 |
| 128 | 3 × 16 | 4 × 4 | 4 | 58 | 6 |
| 256 | 6 × 16 | 8 × 4 | 8 | 118 | 13 |

Rules:
- CP-SAT: 3/8 of the cores, in threads of 16.
- ALNS: 1/8 of the cores, 4 per walker.
- Pricing: 1/32 of the cores.
- Generators: the rest. The masters reuse the generators' cores, since the two phases alternate.
- Production's tiers run once at the start on 16 workers.

### 4.6 Parameters

| Parameter | Value |
|---|---|
| Budget | 7200 s |
| Master time | 10 s (crossover 20 s) |
| Generator variants per patient-day | 12 |
| Noisy masters per round | 3, noise 0.05 |
| ALNS repair time | 10 s |
| ALNS neighbourhood size | starts at 20, bounded 6–60 |
| Simulated-annealing temperature | 30 → 1 |
| CP-SAT thread restarts | at most every 300 s, after 120 s without improvement |
| Stall restart | after 600 s without a new best |
| Elites kept | 8 |
| Pricing solve per patient-day | 10 s, 1 worker |

---

## 5. The lower bound

The question is how to bound the optimum without listing all pathways.

**Master LP.** This is the LP relaxation of the whole-week master in §4.2, over the pathways found so far:
- all hyperedges are rows;
- group nodes and rest-break placements are explicit columns;
- x_p ≥ 0, and the convexity rows keep each x_p ≤ 1.

Solving it with GLOP gives the value z_LP and the dual prices: π_r for every hyperedge row r, and α_k for each patient-day's "exactly one" row.

**Pricing, exact per patient-day.** For each patient-day k, the best reduced cost over **all** its possible pathways, not only the ones found, is

  rc*_k = max_{p ∈ P_k} [ Z(p) − Σ_r π_r a_rp ] − α_k = E_k − min_s [ obj_k(s) + Σ_r π_r a_r(s) ] − α_k

where s ranges over every feasible schedule of the patient-day's production sub-model and obj_k is its production objective.

The minimum is one CP-SAT solve of that sub-model with exact indicators added to the objective:
- *busy(i, t):* a literal forced on when a session (start, length, buffers) staffed by therapist i covers step t, including joint attendees, so it equals the pathway's busy set;
- *equipment per step;*
- *demand, load, tier and billable;*
- *group seats.*

The sub-models are tiny (3–8 candidates, one day), so all 138 are solved to optimality every iteration, 16 at a time. If a solve were cut short, its CP-SAT lower bound would be used, and the bound would stay valid.

**Lagrangian (Farley) bound.** This is valid at every iteration, converged or not:

  **production optimum ≥ E − ( z_LP + Σ_k max(0, rc*_k) )**

Pathways with rc* > 0 join the LP and it is solved again. When no patient-day prices out positive, the bound equals the LP value: the Dantzig–Wolfe bound of the hypergraph model.

**Why it is valid for production's problem:**
- Every master row is implied by production's constraints: no therapist overlap including buffers, equipment capacity, demand ≤ target (a hard constraint in production), weekly capacity, group minimum and maximum, and rest breaks.
- Production constraints the master leaves out can only loosen the LP, which keeps the bound valid (e.g. a patient's weekly day cap).
- Z(p) is computed with optional attendance optimised per patient-day, which can only overstate Σ Z, again on the safe side.
- **Tier locks.** The bound with locks uses tier fulfilment ≥ and billable days ≥ the incumbent's. On this week these equal the optima production *proved* in its presolve: tiers 1–2 at 0 unfulfilled, billable floor 137. Any schedule production can return satisfies them exactly.
- The bound without locks is a pure relaxation, given as a cross-check.
- Checks:
  - GLOP's reduced costs match the formula to 1e-13 at every iteration;
  - pricing solves all finished with status OPTIMAL.

**Results** (computed from the pathways saved by the best run; `bound/`, `results/bound_history.csv`):

| Bound | Value | Iterations to converge | Time |
|---|--:|--:|--:|
| **With production's tier locks** | **3871.67** (integer objective, so ≥ 3872) | 4 | 31 s |
| Without locks (relaxation) | 3673.09 | 18 | 72 s |
| CP-SAT's own best bound, any run | 3544 | – | 2 h |

Every PATH run also reached 3871.67 by itself, through its pricing thread, within about 10 minutes.

![Bound convergence](figures/bound_convergence.png)

---

## 6. CP-SAT baseline
- **What it is:** production's own solve.
  - Production's tiers, then production's weighted phase, with production's solver parameters (symmetry level 2).
  - One CP-SAT solver with all the run's cores as workers ("1 × C"), seed = run seed.
  - The runner is `code/path/cpsat_runner.py --cpsat-threads 1 --workers C`.
- **Tiers:** run on 16 workers, exactly as in PATH runs.
- **Equivalence to production:** this is the same procedure as `handler.solve_scheduling_model`, with access to every improving solution.
- **Output:** the final best schedule is exported through the same production check as PATH's.

---

## 7. Experiments

### 7.1 Machines

| Server | CPU | Cores | Memory | Used for |
|---|---|--:|--:|---|
| energy2 (`energy2.lnx.biu.ac.il`, through VPN) | AMD EPYC 9375F | 128 | – | core scaling 16–128 |
| energy1 (`energy1.lnx.biu.ac.il`, reached from energy2) | Intel Xeon 6767P | 256 | ~1 TB | 256 cores, 3 seeds |

Each run was a Docker container with `--cpus C` and `SOLVER_CPU_BUDGET=C`.
- **energy2:** the 16, 32 and 64-core runs of one method ran together (112 cores), and the 128-core runs alone.
- **energy1:** runs went one at a time.
- PATH and CP-SAT never ran on the same machine at the same time.

### 7.2 Protocol
- **Budget:** 2 h (7200 s) wall clock per run, Oct 28 instance.
- **Seeds:** seed 0 for 16–128 cores; seeds 0, 1, 2 at 256 cores.
- **Reference points:**
  - 4080: the production run;
  - 4072: a 2-h 16-core CP-SAT reference run;
  - 3978: the best 2-h 16-core CP-SAT reference run.
- **Logged:** every improvement, with time and source.

### 7.3 Results

**Final objective after 2 h** (gap = (final − 3871.67) / final):

| Cores | PATH | Gap | CP-SAT alone | Gap | Difference |
|--:|--:|--:|--:|--:|--:|
| 16 | **3943** | 1.81% | 4025 | 3.81% | −82 |
| 32 | **3937** | 1.66% | 3961 | 2.26% | −24 |
| 64 | **3944** | 1.83% | 3973 | 2.55% | −29 |
| 128 | **3931** | 1.51% | 3955 | 2.11% | −24 |
| 256 (seeds 0/1/2) | **3942 / 3929 / 3934** (median 3934) | 1.46–1.78% | 3969 / 3959 / 4028 (median 3969) | 2.21–3.88% | −35 (medians) |

![Final by cores](figures/final_by_cores.png)

**Minutes to reach a target:**

| Run | ≤ 4080 | ≤ 4072 | ≤ 3978 |
|---|--:|--:|--:|
| PATH 16 | 5.2 | 5.2 | 86.8 |
| CP-SAT 16 | 39.4 | 39.4 | – |
| PATH 32 | 3.0 | 3.0 | **6.0** |
| CP-SAT 32 | 7.2 | 7.2 | 96.5 |
| PATH 64 | 2.9 | 3.2 | **9.5** |
| CP-SAT 64 | 20.3 | 20.4 | 101.6 |
| PATH 128 | 2.5 | 2.5 | **4.4** |
| CP-SAT 128 | 15.5 | 20.6 | 58.7 |
| PATH 256 s0 / s1 / s2 | 2.0 / 2.0 / 2.7 | 2.0 / 2.2 / 2.7 | **4.4 / 9.1 / 2.8** |
| CP-SAT 256 s0 / s1 / s2 | 10.9 / 9.0 / 10.3 | 10.9 / 9.7 / 11.3 | 97.5 / 72.6 / – |

**Best objective at elapsed time:**

| Run | 5 min | 15 min | 30 min | 60 min | 90 min | 120 min |
|---|--:|--:|--:|--:|--:|--:|
| PATH 16 | 4090 | 4035 | 4035 | 4024 | 3965 | 3943 |
| CP-SAT 16 | 4384 | 4130 | 4098 | 4044 | 4044 | 4025 |
| PATH 32 | 4011 | 3948 | 3944 | 3940 | 3939 | 3937 |
| CP-SAT 32 | 4204 | 4037 | 4002 | 3998 | 3998 | 3961 |
| PATH 64 | 4009 | 3953 | 3946 | 3944 | 3944 | 3944 |
| CP-SAT 64 | 4229 | 4150 | 4000 | 3985 | 3982 | 3973 |
| PATH 128 | 3975 | 3945 | 3939 | 3931 | 3931 | 3931 |
| CP-SAT 128 | 4144 | 4081 | 4057 | 3977 | 3970 | 3955 |
| PATH 256 (median of 3) | 3969 | 3945 | 3939 | 3937 | 3934 | 3934 |
| CP-SAT 256 (median of 3) | 4153 | 4032 | 4001 | 3983 | 3979 | 3969 |

Full per-minute traces: `results/traces_best_by_minute.csv`.

**PATH run statistics** (`results/summary.csv`):

| Run | Rounds | Masters solved | Master rounds improving | of them merges | Crossovers | ALNS moves | ALNS new bests | Pricing iterations | Pathways |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| PATH 16 | 282 | 2538 | 26 | 10 | 1 | 1254 | 35 | 401 | 79,449 |
| PATH 32 | 333 | 2997 | 30 | 14 | 5 | 1244 | 32 | 384 | 84,261 |
| PATH 64 | 337 | 3033 | 24 | 12 | 3 | 2510 | 17 | 603 | 83,177 |
| PATH 128 | 343 | 3087 | 26 | 14 | 4 | 4984 | 41 | 946 | 87,983 |
| PATH 256 s0 | 322 | 2898 | 18 | 9 | 2 | 9764 | 40 | 970 | 82,223 |
| PATH 256 s1 | 319 | 2871 | 17 | 9 | 1 | 9748 | 51 | 992 | 83,266 |
| PATH 256 s2 | 331 | 2979 | 18 | 11 | 3 | 9770 | 34 | 1063 | 84,433 |

- **Rejected merges:** 1–7 per run. When separate masters' changes did not fit together, the merge was infeasible in production and was rejected, as designed. All accepted schedules passed.
- **Sources of new bests** (`results/path_new_best_sources.csv`):
  - early on, mostly the CP-SAT threads, which descend quickly from the tiers;
  - after 15 minutes, mostly ALNS, then masters and crossover. For example, PATH 128 got 6 from ALNS, 5 from masters and 1 from crossover; PATH 16 got 24 from CP-SAT, 11 from ALNS and 9 from masters.

### 7.4 Feasibility of every saved schedule
Each run's best schedule was fixed in a **fresh** production model: presence, start, length, therapist and joint attendance. Production's weighted objective was then solved over what remains (rest-break placement). Production's `build_rehab_response` wrote `output.json`, with its stats.

Production's own comparison script (`code/compare.py`) gives, for all 14 outputs and the production run (`results/output_kpis_vs_production.csv`):

| | Production | 14 runs (CP-SAT and PATH) |
|---|--:|--:|
| Objective | 4080 | 3929–4028; each matches its run exactly |
| Unfulfilled sessions | 58 | 57–58 |
| Patient sessions | 494 | 494–495 |
| Group sessions | 14 | 14 |
| Patients scheduled / patient-days used | 55 / 138 | 55 / 138 |
| Billable days (KPI) | 137 (99.28%) | 137 (99.28%) |
| Mandatory, not-with, group capacity, weekly capacity, gym, therapist overlap, admin meeting, time-window violations | 0 | **0 in every run** |

So PATH matches production's KPIs (same unfulfilled count, same billable days, zero violations) and gets its lower objective from the soft terms: therapist preference, gaps, durations, gym order.

### 7.5 Caveats
- **One week** (Oct 28, Ramat Gan), which is also the week the method was developed on. Test weeks (other Ramat Gan weeks, and the trauma unit reported separately) have not been run yet.
- **Seeds:** one seed per core count from 16 to 128. The PATH lead (24–82) is larger than CP-SAT's seed-to-seed spread at those core counts, but the 3-seed comparison exists only at 256 cores.
- **Different CPUs:** the 256-core runs are on a different machine (Intel) from the 16–128-core runs (AMD), so the 256 row is not directly comparable to the others.
- **ALNS temperature:** the simulated annealing accepted almost every move (T from 30 is high relative to typical moves). A faster cooling schedule is a likely improvement.
- **More cores:** PATH gains little beyond 32 cores on this instance (3931–3944).

---

## 8. Locations and files

### 8.1 Package on energy2 (everything, including patient-level data)
`energy2:~/studies/reuth/package/reuth_path_study/`, zipped as `~/studies/reuth/package/reuth_path_study.zip`. Folders and files are readable only by the owner. The summary zip `reuth_path_study_summary.zip` holds this report, the figures, the code and every aggregate result, without patient-level files.

```
REPORT.md                      this report
data/input.json                the Oct 28 input (patient-level data)
data/production_output.json    production's own 2-h output (objective 4080)
runs/energy2_core_scaling/     cpsat16|32|64|128-s0, path16|32|64|128-s0
runs/energy1_256_cores/        cpsat256-s0..2, path256-s0..2
    <run>/input.json           copy of the input the run used
    <run>/schedule.json        best schedule: one row per session (candidate id, start step, length, therapist, attendees)
    <run>/output.json          production's response for that schedule (sessions, stats, violations, KPIs)
    <run>/feasibility.json     production re-solve: status, objective match, violation counts
    <run>/result.json          run summary: config, objective trace with sources, bounds, statistics
    <run>/progress.log         full log of the run
    <run>/pool.pkl             PATH runs only: every pathway found (about 80k)
bound/with_locks/              bound.json, bound.log, input.json, schedule.json
bound/without_locks/           bound_nolocks.json, bound_nolocks.log, input.json, schedule.json
code/path/                     PATH and baseline code (see 8.3)
code/                          Dockerfile, requirements-public.txt, pyrun.sh, compare.py, status.py
results/                       summary.csv, traces_best_by_minute.csv, traces_per_minute.csv, path_new_best_sources.csv,
                               bound_history.csv, output_kpis_vs_production.csv
figures/                       objective_over_time.png, final_by_cores.png, bound_convergence.png (in the summary zip)
docs/                          reuth_rules.md, reuth_bl_rules_map.md, nitzan_onboarding_2026-10-25.md
```

### 8.2 Working locations

| Server | Path | What |
|---|---|---|
| energy2 | `~/studies/reuth/` | Study root |
| energy2 | `~/studies/reuth/data/prod/` | Production's 30 historical Reuth runs (input + output each); this week is `2026-10-28T08-46-19-231574/` |
| energy2 | `~/studies/reuth/code/svc-algo-optimizations/` | Opmed's solver at `83f41f9` |
| energy2 | `~/studies/reuth/code/svc-rehab-bff/` | Reuth BFF at `a61ad90` |
| energy2 | `~/studies/reuth/code/pkgs/` | The four private packages |
| energy2 | `~/studies/reuth/docker/` | Image build, `pyrun.sh`, `compare.py` |
| energy2 | `~/studies/reuth/path/` | Working code. `run_path4.py` is the PATH runner (`path_runner.py` in the package); `run_path3.py` holds the CP-SAT runner (`cpsat_runner.py`, CP-SAT part only). The other modules are identical. |
| energy2 | `~/studies/reuth/runs/scale/` | Core-scaling runs |
| energy2 | `~/studies/reuth/runs/status.py` | Live status table |
| energy1 | `~/studies/reuth/` | Image, code, the Oct 28 input |
| energy1 | `~/studies/reuth/runs/bench256/` | 256-core runs |

### 8.3 Code (`code/path/`)

| File | What it does |
|---|---|
| `core.py` | Instance loading; patient-day sub-models; pathway construction with exact Z(p) and its hyperedges |
| `master.py` | The hypergraph master (CP-SAT): regions, groups, rest breaks, tier locks, optional noise |
| `gen.py` | Per-patient-day pathway generators: fit, relax, ban, drop |
| `prod.py` | Production's model and lexicographic tiers; fixing a schedule and evaluating it in production |
| `export.py` | Re-solves a schedule in a fresh production model; writes production's `output.json`, `schedule.json`, `feasibility.json` |
| `bound.py` | Master LP + exact pricing + Lagrangian bound (column generation) |
| `cpsat_runner.py` | The CP-SAT baseline; also the restartable CP-SAT thread PATH uses |
| `path_runner.py` | PATH: CP-SAT threads, ALNS + simulated annealing, pricing thread, generators, parallel and noisy masters, crossover, merging with production checks, elites, export |

### 8.4 Reproduce
From the package folder, with the image `reuth-algo:83f41f9` (build with `docker build -f code/Dockerfile` from `~/studies/reuth`):

```bash
C=16   # cores for this run
D="docker run --rm --user $(id -u):$(id -g) --cpus $C --tmpfs /tmp/prometheus_multiproc:mode=1777 \
   -e PYTHONPATH=/app:/pkg -e SOLVER_CPU_BUDGET=$C -e MAX_REHAB_SOLVER_TIME=100000 \
   -v $PWD/code:/pkg -v $PWD:/work -w /work reuth-algo:83f41f9 python -u"
# PATH on C cores
$D /pkg/path/path_runner.py data/input.json out/path-$C --cores $C --seed 0 --seconds 7200 --target 3978
# CP-SAT alone on C cores
$D /pkg/path/cpsat_runner.py data/input.json out/cpsat-$C --cpsat-threads 1 --workers $C --tier-workers 16 --seed 0 --seconds 7200 --target 3978
# Lower bound from any run folder (input.json + schedule.json [+ pool.pkl])
$D -m path.bound out/path-$C --procs 16            # with production's tier locks
$D -m path.bound out/path-$C --procs 16 --no-locks # relaxation
# Status of runs, and production's comparison of outputs
python3 code/status.py runs/energy2_core_scaling
python3 code/compare.py production=data/production_output.json path=runs/energy1_256_cores/path256-s1/output.json
```
