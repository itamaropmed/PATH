# PATH vs production on the Mayo CT staffing input (17–18 Dec 2026)

Input: Benjy's 24-week Gen2 input (`data/raw/ukg_poc_input_24w.json`, 132 staff, 7,360 shifts, 9,024 positions).
Production: `staff_rostering_optimization` at main 2591c0c, Hexaly 15.0, on energy2. Every final schedule is scored by
production's own model (`tools/prod_score.py`, constraint-checker mode) and by the independent validator
(`tools/validate.py`).

Objectives in production's priority order: unfilled shifts P1 / P2 / P3, missing positions P1 / P2 / P3, capacity
deviation, the weekly-hours violation (hours over the weekly cap, summed), then per-person terms.

## Fair benchmark

Protocol (`tools/bench_fair.sh`, `tools/bench_fair_v2.sh`, `tools/bench_fair64.sh`, analysis `tools/bench_analyze.py`):

- Same hardware per run: 16 cores (production 16 threads; PATH 4 sub-solves x 4 threads), and a second arm at 64 cores
  (production 64 threads; PATH 8 x 8).
- Same budget: 30 minutes per run. Production's clock is its solver time only, so its ~2 minutes of model building are
  not charged. PATH's clock counts everything: its start (production's own 30-second run of the same seed, 16 threads,
  2.0–2.9 min wall), the model export (94 s; after the start in the earlier configuration, beside it in the current
  one) and the search.
- Seeds 0–4 at 16 cores, 0–2 at 64 cores; paired by seed. Production runs with no early stop.
- Best-so-far read at 1, 2, 5, 10, 15 and 30 minutes from production's progress trace and PATH's log; win/tie/loss and
  the exact paired Wilcoxon signed-rank test per field and time.

### 16 cores, 5 seeds

PATH here (`tools/bench_fair_v2.sh`) runs 4 sub-solves x 4 threads of 30 s, holds objectives already at their known
floor (P1 = 1, P2 = 22, capacity deviation 0) instead of re-solving them, passes a sub-solve's unused time to its next
level, and after the coverage rounds frees the people over their weekly cap plus 30% of the rest. The model export
runs next to production's 30-second start (about one core beside its 16 threads), so PATH's clock starts at the later
of the two (2.0–2.9 min).

| Time | Unfilled P3 prod | Unfilled P3 PATH | Missing P3 prod | Missing P3 PATH | Weekly prod | Weekly PATH |
|---|---|---|---|---|---|---|
| 1 min | 240–251 | — | 303–315 | — | 324–576 | — |
| 2 min | 229–237 | — | 292–300 | — | 182–419 | — |
| 5 min | 226–227 | 152–206 | 289–290 | 216–269 | 43–70 | 162–567 |
| 10 min | 226 | 77–108 | 289 | 140–171 | 26–38 | 31–197 |
| 15 min | 226 | 63–67 | 289 | 126–130 | 25–34 | 1.5–26 |
| 30 min | 226 | **63–67** | 289 | **126–130** | 24–31 | **0–1.5** |

PATH win / tie / loss over the 5 seeds (one-sided exact Wilcoxon p for "PATH better"):

| Field | 5 min | 10 min | 15 min | 30 min |
|---|---|---|---|---|
| Unfilled P3 | 5/0/0 (p = 0.031) | 5/0/0 (p = 0.031) | 5/0/0 (p = 0.031) | 5/0/0 (p = 0.031) |
| Missing P3 | 5/0/0 (p = 0.031) | 5/0/0 (p = 0.031) | 5/0/0 (p = 0.031) | 5/0/0 (p = 0.031) |
| Weekly violation | 0/0/5 | 1/0/4 | 4/0/1 (p = 0.063) | 5/0/0 (p = 0.031) |
| Whole objective vector (lexicographic) | | | | 5/0/0 |

Final schedules at 30 minutes:

| Seed | Production | PATH |
|---|---|---|
| 0 | 1 / 22 / 226, missing 289, weekly 27.0 | 1 / 22 / 67, missing 130, weekly 0.0 |
| 1 | 1 / 22 / 226, missing 289, weekly 31.0 | 1 / 22 / 64, missing 127, weekly 0.0 |
| 2 | 1 / 22 / 226, missing 289, weekly 24.0 | 1 / 22 / 63, missing 126, weekly 0.0 |
| 3 | 1 / 22 / 226, missing 289, weekly 30.0 | 1 / 22 / 63, missing 126, weekly 0.5 |
| 4 | 1 / 22 / 226, missing 289, weekly 26.5 | 1 / 22 / 63, missing 126, weekly 1.5 |

Three of the five reach the proven optimum of 63 unfilled P3 shifts. An earlier configuration (2 sub-solves x 8
threads of 60 s, every level re-solved, export after the start; `tools/bench_fair.sh`, results in `runs/bench`) also
won coverage in every seed from 10 minutes (65–83 at 30 minutes) but lost the weekly violation in 4 of 5 seeds
(12–176 against 24–31).

### 64 cores, 3 seeds

This arm used the earlier configuration (8 sub-solves x 8 threads of 60 s, every level re-solved, export after the
start).

| Time | Unfilled P3 prod | Unfilled P3 PATH | Missing P3 prod | Missing P3 PATH | Weekly prod | Weekly PATH |
|---|---|---|---|---|---|---|
| 1 min | 254–270 | — | 317–333 | — | 493–586 | — |
| 2 min | 232–239 | — | 295–302 | — | 260–296 | — |
| 5 min | 226–228 | 252–270 | 289–291 | 315–334 | 62–89 | 477–698 |
| 10 min | 226 | 148–161 | 289 | 212–224 | 31–44 | 269–429 |
| 15 min | 226 | 67–72 | 289 | 130–135 | 26–34 | 48–93 |
| 30 min | 226 | **63** | 289 | **126** | 25–31 | **0–25** |

At 30 minutes PATH is better on every field in all 3 seeds (unfilled P3, missing P3 and weekly violation 3/0/0;
with 3 seeds the smallest possible one-sided p is 0.125). Final schedules: production 1 / 22 / 226 / 289 with weekly
29.0, 25.0, 31.0; PATH 1 / 22 / 63 / 126 with weekly 25.0, 0.0, 0.0.

### What this shows

- Production's unfilled P3 stays at 226 from about 5 minutes on, in every seed at 16 and 64 cores; longer runs only
  improve the weekly-hours term.
- PATH has no schedule for its first 2.0–2.9 minutes (production's 30-second start), so production leads at 1 and 2
  minutes. From 5 minutes PATH has far better coverage in every seed.
- At 16 cores PATH reaches 63–67 unfilled P3 by 15 minutes and is better on every field in every seed at 30 minutes,
  with the weekly violation at 0–1.5 against production's 24–31. Production's weekly violation is lower at 5 and 10
  minutes, while PATH is still filling shifts.
- At 64 cores (earlier configuration) PATH reaches the proven coverage optimum (63) in every seed by 30 minutes and
  also has the lower weekly violation in all three.
- Statistics: 5 seeds is the minimum for a one-sided p below 0.05 (0.031 when every seed wins); two-sided, 5 seeds can't
  go below 0.0625. Comparing all 5 PATH finals with all 5 production finals unpaired (every PATH value better) gives
  p = 0.004 one-sided.

## Optimality

- Unfilled P1 = 1 and P2 = 22 are optimal: none of those 23 shifts has an eligible person (skill, site, availability,
  PTO).
- Unfilled P3 = 63 is optimal: `tools/hx_bound.py` minimized unfilled P3 on the exact translated model with all
  191,716 assignment decisions free and P1, P2 at their optimum; CP-SAT returned OPTIMAL with bound 63 in 355 s.
  The proof holds for the translated model; the translation reproduces production's scorer term for term on every
  schedule checked, and every translated solution scored identically in production.
- Weekly violation 0 (reached in 3 of 5 seeds at 16 cores and 2 of 3 at 64 cores) is optimal.
- Missing P3 (126) and the per-person terms are not proven.

## Checks of the final schedules

| Schedules | Production's scorer | Validator |
|---|---|---|
| PATH 16 cores, seeds 0–4 | feasible, 0 broken constraints, 0 assignments outside the model, objectives identical to PATH's own evaluation | 0 hard violations; P3 positions 4,170–4,174 / 4,300 |
| PATH 16 cores, earlier configuration, seeds 0–4 | feasible, 0 broken, 0 outside the model | 0 hard violations; 4,154–4,172 / 4,300 |
| Production 30 min, seeds 0–4 | (Hexaly output) | 0 hard violations; P3 positions 4,011 / 4,300 |
| PATH 64 cores, seeds 0–2 | feasible, 0 broken constraints, 0 assignments outside the model, objectives identical | 0 hard violations; P3 positions 4,174 / 4,300 |

## Method

1. `tools/hx_export.py` builds production's Hexaly model for the input (converter, `prepare_input`, model builder,
   unchanged) and writes it as a flat expression graph: 12.7 M expressions, 1.13 M hard constraints, 558 objectives,
   191,716 assignment decisions.
2. `tools/hx_cpsat.py` evaluates that graph for any schedule (5 s for the full model) and turns a sub-problem into
   CP-SAT: decisions outside the neighbourhood are fixed, everything that depends only on them is folded to its value,
   and the rest is translated exactly (integer-scaled linear arithmetic, reified comparisons, boolean logic).
   Objectives are solved in priority order.
3. `tools/hx_path.py` re-solves one-week neighbourhoods in parallel from the same incumbent and merges each result
   only if the full model has no broken constraint and the objective vector improves lexicographically. Rounds
   alternate even and odd weeks, then staggered weeks with 70% of the staff free, so every boundary moves.

## Caveats

- The `preferences` term (last in the order) isn't compared: the scorer leaves its auxiliary booleans unset.
- In this input every technologist has FTE 1.0 (sum 132) and weekly capacity well above demand; the real roster
  (Scheduling workflows.xlsx) has FTE 124.4 over 135 people plus PTO, trainees and rotations. The real problem is
  tighter; Benjy offered real input from the 16 Dec Mayo meeting.
- One input. energy2 is shared with other users (load ~50 of 128 cores during the runs), which affects both methods.

## Reproduce

```bash
CPUS=4 code/py.sh tools/hx_export.py --input data/raw/ukg_poc_input_24w.json --out runs/hx/full
tools/bench_fair.sh          # 16-core production runs and the earlier PATH configuration -> runs/bench
tools/bench_fair_v2.sh       # 16-core PATH arm, current configuration -> runs/bench_v2
tools/bench_fair64.sh        # 64-core arm -> runs/bench64
python3 tools/bench_analyze.py runs/bench_v2 5
python3 tools/bench_analyze.py runs/bench64 3
CPUS=48 code/py.sh tools/hx_bound.py runs/hx/full runs/hx/path3/output.json runs/hx/bound_p3 3600 48
```
