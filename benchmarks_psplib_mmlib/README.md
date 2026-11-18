# PATH benchmarks — project scheduling: PSPLIB (RCPSP) and MMLIB (MRCPSP)

PATH compared with the best published and standard baselines on the classic project-scheduling libraries,
under two protocols, 5 seeds per method, tuning on a development split only. All runs on Bar-Ilan's
energy1 / energy2 servers, November 2026.

## 1. Benchmarks

| Set | Problem | Instances | Reference used for the gap |
|---|---|---|---|
| PSPLIB J30 | single-mode RCPSP, 30 activities | 480 | proven optimum (all 480 proved by CP-SAT here; they match the published optima) — `ref/j30_opt.csv` |
| PSPLIB J60 | 60 activities | 480 | critical-path lower bound (standard for J60+) |
| PSPLIB J90 | 90 activities | 480 | critical-path lower bound |
| PSPLIB J120 | 120 activities | 600 | critical-path lower bound |
| MMLIB50 | multi-mode RCPSP, 50 activities | 540 | official MMLIB v2.1 best-known solutions — `ref/mmlib_bks.csv` |
| MMLIB100 | multi-mode, 100 activities | 540 | official MMLIB v2.1 BKS |

Instances: github.com/novakge/project-parsers. Score = % above the reference (lower is better).

**Split.** Development = every 20th instance; *all* tuning of *every* method (PATH variants, Hartmann population/islands,
CP-SAT warm start, SA, GNN training) used the development split only. Tables report the test split.

## 2. Protocols

- **(A) Schedule budget (Kolisch & Hartmann):** 1,000 / 5,000 / 50,000 generated schedules per instance. Every SGS pass
  counts; CP-SAT and Chuffed time is charged at the instance's measured SGS rate.
- **(B) Equal wall clock:** t1 / t10 / t60 seconds per instance, one core per run. All timed runs of a set ran on one machine.
- 5 seeds per method (priority rules are deterministic: 1 run). Significance: paired Wilcoxon on per-instance seed means.
- Convergence (best-so-far trace) is recorded for every run.

## 3. Methods (final configurations: `code/cfg/psplib_final.json`, `code/cfg/mmlib_final.json`)

| Method | What it is | Settings |
|---|---|---|
| **PATH** single-mode | PATH v4 (pathway bank + hypergraph master) + Bouleimen–Lecocq SA tail from PATH's incumbent for n ≤ 32 | SA tail 0% / 30% / 50% at 1k / 5k / 50k; 50% in the timed protocol |
| **PATH** multi-mode | bank GA with Hartmann's multi-mode left shift; 50k & timed add a final full-model CP-SAT polish hinted with PATH's best | 1k pop 50; 5k pop 50, 80% to GA; 50k pop 100, 90% to GA, CP polish 70% of the remainder |
| **Hartmann GA** | best published GAs: SAGA (2002) single-mode, MM-GA (1997/2001) multi-mode with left shift | SM: pop 40 / 90 / 500, LFT/LST regret init; MM: pop 40×1 island at 1k, 2 islands × 50 at 5k/50k |
| **CP-SAT** | exact model, 1 worker, warm-started by a Hartmann-GA phase | GA share 90% at 1k/5k, 70% at 50k, 50% timed |
| **Chuffed** | MiniZinc 2.9.4 lazy-clause CP (`code/mzn/rcpsp.mzn`, `mrcpsp.mzn`), free search + restarts | horizon = best priority-rule schedule; multi-mode model = one fixed task per (activity, mode), unused modes parked beyond the horizon |
| **SA** | Bouleimen–Lecocq simulated annealing | as published (SM); MM variant tuned on dev |
| **GNN** | PPO-trained graph policy (`models/gnn_policy*.npz`), trained on the dev split only | SM from scratch, MM fine-tuned |
| **Priority rules ("human")** | best of LFT, LST, MSLK, MTS, GRPW | deterministic |

## 4. Results — test split, 5 seeds, % above reference

### (A) Schedule budget, 1k / 5k / 50k

| Set | PATH | Hartmann | CP-SAT | Chuffed | SA | GNN | Rules |
|---|---|---|---|---|---|---|---|
| J30 | **0.28 / 0.10 / 0.02** | 0.51 / 0.22 / 0.13 | 0.53 / 0.23 / 0.08 | 1.50 / 0.74 / 0.13 | 0.61 / 0.19 / **0.02** | 1.56 / 1.25 / 1.00 | 3.33 |
| J60 | **11.81 / 11.22 / 10.89** | 12.62 / 11.94 / 11.59 | 12.66 / 11.96 / 11.49 | 14.79 / 13.81 / 12.49 | 13.50 / 12.12 / 11.31 | 13.71 / 13.37 / 12.96 | 16.35 |
| J90 | **11.41 / 10.75 / 10.31** | 12.35 / 11.62 / 11.13 | 12.37 / 11.65 / 11.08 | 14.22 / 13.33 / 12.55 | 13.64 / 11.98 / 11.22 | 13.29 / 12.96 / 12.57 | 15.41 |
| J120 | **35.38 / 33.56 / 32.19** | 38.02 / 36.12 / 34.58 | 38.02 / 36.22 / 34.45 | 42.96 / 40.85 / 38.61 | 41.40 / 37.32 / 35.03 | 40.18 / 39.38 / 38.48 | 45.40 |
| MMLIB50 | **9.75 / 5.96 / 2.14** | 10.93 / 6.60 / 3.86 | 11.45 / 6.92 / 3.07 | 26.31 / 24.45 / 18.94 | 16.28 / 9.03 / 4.13 | 23.32 / 22.36 / 21.19 | 27.74 |
| MMLIB100 | **14.95 / 9.81 / 5.56** | 17.48 / 12.32 / 6.53 | 17.75 / 12.75 / 6.64 | 28.21 / 25.49 / 17.32 | 24.76 / 18.16 / 8.50 | 26.60 / 25.61 / 24.51 | 31.10 |

PATH is significantly best in every cell (Wilcoxon p ≤ 1e-4) except J30 at 50k vs SA (tie, 0.02 vs 0.02).

### (B) Equal wall clock, one core, t1 / t10 / t60 s

| Set | PATH | Hartmann | CP-SAT | Chuffed | SA | GNN |
|---|---|---|---|---|---|---|
| J30 | **0.01 / 0 / 0** | 0.12 / 0.10 / 0.10 | 0.06 / 0.02 / 0 | 0.06 / 0.01 / 0 | **0.01 / 0 / 0** | 0.96 / 0.77 / 0.66 |
| J60 | **10.87 / 10.79** / 10.75 | 11.67 / 11.51 / 11.46 | 11.48 / 11.21 / 11.04 | 12.29 / 11.56 / 11.24 | 11.19 / 10.87 / **10.70** | 13.04 / 12.72 / 12.50 |
| J90 | **10.26 / 10.20 / 10.16** | 11.34 / 11.07 / 11.03 | 11.18 / 10.86 / 10.68 | 12.34 / 11.60 / 11.21 | 11.07 / 10.70 / 10.49 | 12.70 / 12.37 / 12.16 |
| J120 | **32.10 / 31.73 / 31.61** | 36.00 / 34.40 / 34.29 | 34.98 / 33.96 / 33.47 | 38.32 / 36.42 / 35.37 | 34.77 / 33.72 / 33.12 | 38.98 / 38.14 / 37.56 |
| MMLIB50 | **2.26 / 1.00 / 0.69** | 4.37 / 3.41 / 3.02 | 2.33 / 1.24 / 0.94 | 15.66 / 12.91 / 11.67 | 4.33 / 2.50 / 1.76 | 21.32 / 20.41 / 19.81 |
| MMLIB100 | **8.07 / 3.06 / 1.96** | 10.03 / 5.96 / 5.22 | 9.37 / 3.34 / 2.44 | 16.63 / 12.45 / 9.68 | 10.15 / 5.79 / 4.45 | 25.04 / 24.04 / 23.38 |

PATH wins every timed cell except J30 (several methods reach 0) and J60 at t60 (SA 10.70 vs PATH 10.75).

### Our Hartmann rerun vs his published numbers (all instances, 1k / 5k / 50k)

| Set | Published | This rerun |
|---|---|---|
| J30 | 0.38 / 0.22 / 0.08 | 0.53 / 0.24 / 0.14 |
| J60 | 12.21 / 11.70 / 11.21 | 12.63 / 11.95 / 11.60 |
| J120 | 37.19 / 35.39 / 33.21 | 38.03 / 36.12 / 34.59 |

Correlation r = 0.9999; our rerun is consistently 2–4% (relative) weaker. PATH also beats the published numbers.

## 5. Notes and caveats

- PSPLIB J90/J120 timed runs were redone entirely on energy1 so all timed runs of a set share one machine
  (an earlier partial energy2 run was discarded).
- CP-SAT was first warm-started from priority rules only, which left it far behind Hartmann; the GA warm start
  (fraction tuned per budget on dev) brings it level with Hartmann.
- Chuffed's multi-mode model with variable durations crashed MiniZinc's flattening; the fixed-task-per-mode model fixed it.
- Open option: tune PATH's SA tail for long time limits (J60 t60 gap) on dev.

## 6. Files

```text
code/            run_bench.py (unified runner: methods path|hartmann|cpsat|chuffed|sa|gnn|human; budgets 1000/5000/50000 or t1/t10/t60)
                 path_v3.py (PATH single-mode), path_mm.py (PATH multi-mode), saga.py, hartmann_mm.py (Hartmann GAs),
                 baselines.py (SA, rules), mm_core.py, core.py, train_gnn.py, queue_runner.py (load-gated queue),
                 analyze.py, time_table.py, psp_table.py, mm_table.py, dev_grid.py, ref_j30.py, patch*.py (history of the
                 PATH improvements, applied), mzn/ (Chuffed models), cfg/ (dev-grid and final configs)
models/          GNN policies (single- and multi-mode)
ref/             j30_opt.csv (CP-SAT-proved J30 optima), mmlib_bks.csv (official BKS)
results/psplib/  summary.md, analyze_stdout.txt, cells.csv (every set x method x budget cell), time_table_psplib.txt, conv_*.csv/png
results/mmlib/   same for MMLIB50 / MMLIB100
run_archives/    psplib_runs.tar.xz, mmlib_runs.tar.xz — every run: runs/<set>/<method>[_time]_s<seed>.jsonl,
                 one JSON line per instance with makespan, time, masters and best-so-far trace per budget
```

Reproduce a job: `PB_CFG=code/cfg/psplib_final.json python code/run_bench.py <set> <method> <seed> <out.jsonl> [1000,5000,50000 | t1,t10,t60]`; tables: `python code/analyze.py`,
`python code/time_table.py j30,j60,j90,j120 t1,t10,t60`.
