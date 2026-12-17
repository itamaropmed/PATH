# PATH vs production on the Mayo CT staffing input (17 Dec 2026)

Input: Benjy's 24-week Gen2 input (`data/raw/ukg_poc_input_24w.json`, 132 staff, 7,360 shifts, 9,024 positions).
Production: `staff_rostering_optimization` at main 2591c0c, Hexaly 15.0, run on energy2. Every schedule below is scored
by production's own model (`tools/prod_score.py`, constraint-checker mode) and checked by the independent
validator (`tools/validate.py`).

## Results

Objectives in production's priority order: unfilled shifts P1 / P2 / P3, then missing positions P1 / P2 / P3,
capacity deviation, then the weekly-hours violation (hours over the weekly cap, summed), then per-person terms.

| Run | Unfilled P1 / P2 / P3 | Missing P3 | Weekly violation | Feasible | Wall time |
|---|---|---|---|---|---|
| Production output shipped with the input | 1 / 22 / 244 | 307 | 755.0 | no (6 rest-gap breaks) | — |
| Production 30 s, seeds 0–2, 16 threads | 1 / 22 / 252–270 | 315–334 | 476.5–698.0 | yes | 2.6–2.9 min |
| Production 5 min, seeds 0–2, 16 threads | 1 / 22 / 226–227 | 289–290 | 85.5–119.0 | yes | 7.1–7.3 min |
| Production 30 min, seed 0, 16 threads | 1 / 22 / 226 | 289 | 27.0 | yes | 32 min |
| Production 30 min, seed 0, 64 threads | 1 / 22 / 226 | 289 | 29.0 | yes | 32 min |
| PATH, production-engine candidates (2 passes from the 5-min schedule) | 1 / 22 / 106 | 169 | — | yes | 7 + 39 min |
| **PATH, CP-SAT on the production model (from the 5-min schedule)** | **1 / 22 / 63** | **126** | **0.0** | **yes** | **7 + 10.4 min to best** |

- The two P1/P2 values are optimal: none of those 23 shifts has an eligible person (skill, site, availability, PTO).
- The weekly violation of the final PATH schedule is 0, its lower bound.
- Production's unfilled P3 stays at 226 from 5 minutes on, at any seed or thread count we tried; the 30-minute run's
  last improvement was at 1,792 s of 1,800, all on the weekly-hours term.
- The independent validator agrees: 0 hard violations; P3 positions filled 4,174 / 4,300 for PATH against
  4,011 / 4,300 for production at 5 and 30 minutes.

### PATH convergence (CP-SAT, from production's 5-minute schedule)

| PATH time | Unfilled P3 | Missing P3 | Weekly violation |
|---|---|---|---|
| 0 | 226 | 289 | 119.0 |
| 1.5 min | 158 | 221 | 71.5 |
| 2.8 min | 105 | 168 | 47.0 |
| 3.9 min | 98 | 161 | 34.0 |
| 5.0 min | 77 | 140 | 18.0 |
| 6.1 min | 70 | 133 | 11.0 |
| 8.4 min | 63 | 126 | 2.5 |
| 10.4 min | 63 | 126 | 0.0 |

One seed, one input. Times are on energy2 (128 cores, shared with other users), PATH using up to 12 parallel
sub-solves of 6–8 threads each.

## Method

1. `tools/hx_export.py` builds production's Hexaly model for the input (converter, `prepare_input`, model builder,
   unchanged) and writes it as a flat expression graph: 12.7 M expressions, 1.13 M hard constraints, 558 objectives,
   191,716 assignment decisions (operators: sum, sub, prod, max, comparisons, and/or/not, constants).
2. `tools/hx_cpsat.py` evaluates that graph for any schedule (5 s for the full model; matches production's scorer
   term for term) and turns a sub-problem into CP-SAT: decisions outside the neighbourhood are fixed, everything that
   depends only on them is folded to its value, and the rest is translated exactly (integer-scaled linear arithmetic,
   reified comparisons, boolean logic). Objectives are solved in priority order.
3. `tools/hx_path.py` re-solves one-week neighbourhoods in parallel from the same incumbent and merges each result
   only if the full model has no broken constraint and the objective vector improves lexicographically. Rounds
   alternate the weeks (and, in a second phase, free 70% of the staff in staggered weeks), so every boundary moves.
4. The final schedule is re-scored by production's Hexaly model and by the validator.

Two-week neighbourhoods were too large for 90 s sub-solves and gave no accepted move; one-week ones work.

## Caveats

- The `preferences` term (last in the order) isn't compared: the scorer leaves its auxiliary booleans unset.
- In this input every technologist has FTE 1.0 (sum 132) and weekly capacity well above demand; the real roster
  (Scheduling workflows.xlsx) has FTE 124.4 over 135 people plus PTO, trainees and rotations. The real problem is
  tighter, and Benjy offered real input from the 16 Dec Mayo meeting.
- One seed so far; more seeds and a start from production's 30-second schedule are next.

## Bound

P1 and P2 are optimal (no eligible staff). For P3, a hand-written relaxation (`tools/coverage_bound.py`) proved too
loose (it allowed schedules production rejects). `tools/hx_bound.py` bounds unfilled P3 on the exact translated model
instead (all 191,716 decisions free, P1/P2 held at their optimum); its result goes here when it finishes.

## Reproduce

```bash
CPUS=4 code/py.sh tools/hx_export.py --input data/raw/ukg_poc_input_24w.json --out runs/hx/full
E=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(0,24,2)))")
O=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(1,23,2)))")
CPUS=80 code/py.sh tools/hx_path.py --model runs/hx/full --input data/raw/ukg_poc_input_24w.json \
  --start runs/prod/t300-s0/output.json --out runs/hx/path1 --rounds "$E;$O" --sweeps 3 --jobs 12 --workers 6 --seconds 60
R0=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(0,24,3)))")
R1=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(1,24,3)))")
R2=$(python3 -c "print('|'.join(f'{w}-{w+1}' for w in range(2,24,3)))")
CPUS=80 code/py.sh tools/hx_path.py --model runs/hx/full --input data/raw/ukg_poc_input_24w.json \
  --start runs/hx/path1/output.json --out runs/hx/path3 --rounds "$R0;$R1;$R2" --sweeps 3 --jobs 8 --workers 8 \
  --seconds 60 --share 0.7
code/py.sh tools/prod_score.py --input data/raw/ukg_poc_input_24w.json --schedule runs/hx/path3/output.json \
  --out runs/hx/path3/prod_score.json
```
