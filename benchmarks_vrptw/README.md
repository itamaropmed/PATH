# PATH benchmarks — vehicle routing with time windows (VRPTW / CVRPTW)

PATH compared with the strongest published routing solvers and the same method families as the project-scheduling
benchmark (GA, SA, CP-SAT, GNN, a human-designed rule), on every Solomon and Gehring–Homberger class, under equal
wall clock, 5 seeds per method, tuning on a development split only. Final numbers come from the **fair rerun**
(18 Nov 2026), in which all methods ran interleaved job by job on the same machine at the same load.

## 1. Benchmarks

| Set | Customers | Instances | Classes |
|---|---|---|---|
| Solomon | 100 | 56 | C1 (9), C2 (8), R1 (12), R2 (11), RC1 (8), RC2 (8) |
| GH200 / GH400 / GH600 / GH800 / GH1000 | 200 – 1000 | 60 each | C1, C2, R1, R2, RC1, RC2 (10 each) |

- **Source:** github.com/PyVRP/Instances (VRPTW). Every instance has a best-known solution (`.sol`).
- **Convention:** DIMACS — the objective is distance only; distances are truncated to one decimal (integer ×10 internally); the fleet is limited to K vehicles.
- **Score:** % above the best-known solution (lower is better).
- **Feasibility:** every solution passes an independent check (all customers covered once, fleet, capacity, time windows, return to depot).
- **Split:**
  - Development = every 10th instance of each set in sorted order: 36 instances, 6 per set, one per class.
  - **All** tuning of **all** methods used the development split only.
  - The tables report the 320 test instances.

## 2. Protocol

- **Time limits:** equal wall clock on **one core** per run. **Short** = 0.06 s per customer (6 s for Solomon to 60 s for GH1000). **Long** = 0.3 s per customer (30 s to 300 s).
- **Seeds:** 5 seeds per method and instance. I1 is deterministic and runs once.
- **Fairness (fair rerun):**
  - Each set ran entirely on one machine: energy2 (64 physical cores, at most 60 jobs) for Solomon, GH200 and GH400; energy1 (128 physical cores, at most 120 jobs) for GH600, GH800 and GH1000.
  - No other users' jobs were running.
  - Methods are interleaved job by job, and every run records the 1-minute load. The mean load is identical for every method (energy2 53–59, energy1 114–121; `results/load_summary.txt`).
- **Statistics:** paired Wilcoxon on per-instance seed means.
- **Traces:** every run stores its best-so-far trace (time, cost) in the run archives.

## 3. Methods (final configuration: `cfg/vrp_final.json`)

| Method | What it is | Settings |
|---|---|---|
| **PATH v7** | pathway = feasible route; hypergraph with one conflict hyperlink per customer (covered exactly once) plus a fleet hyperlink (≤ K). A route-generating search feeds a route bank; a **local hypergraph master** (CP-SAT exact set partition over the banked routes inside a region of the incumbent) recombines routes; its result is polished by local search. | route generator chosen by size on the dev split — see below |
| ↳ n ≤ 400 | HGS engine (PyVRP 0.11.3 genetic algorithm): routes are harvested from every offspring, and master results join the population | mixed regions (centroid, angular sector, customer neighbourhood); adaptive master share starting at 10%; at the long limit, masters start at 50% of the time with a 5% share |
| ↳ n ≥ 600 | SA engine (annealing over PyVRP's neighbourhood) | a0 = 3, a1 = 0.03 (cost-per-customer units); routes from accepted moves after 60% of the time; masters after 70%; region ≥ 4 routes, up to 200 customers; master improvements update the best solution without resetting the annealing |
| **HGS (GA)** | PyVRP 0.11.3 hybrid genetic search (PyVRP paper), unmodified | defaults |
| **ILS** | PyVRP 0.14.1 iterated local search, unmodified | defaults |
| **SA** | Metropolis acceptance over PyVRP's perturbation + local-search neighbourhood; geometric cooling over the wall clock | a0 = 3, a1 = 0.03 (best of 8 schedules on dev) |
| **CP-SAT** | arc model (AddMultipleCircuit with time and load propagation, fleet ≤ K; arcs = 40 nearest feasible successors + depot arcs + hinted arcs), 1 worker | warm start: PyVRP for 90% of the time (chosen from 50/70/90% on dev) |
| **OR-Tools Routing** | guided local search | first solution: parallel cheapest insertion (path-cheapest-arc failed to find feasible solutions on dev); no seed parameter, so the seed permutes the customer order |
| **GNN** | POMO attention model (RL4CO 0.7), trained by RL on **synthetic** Solomon-like instances only (R/C/RC layouts, short and long horizons) — one model at n = 100 and one at n = 200, about 3 h each on an H200 (`gnn/`) | inference on 1 CPU core: greedy decoding over the 8 symmetry augmentations, then sampling until the time limit; the n = 100 model for Solomon, the n = 200 model for GH |
| **Human: Solomon I1** | sequential insertion heuristic (Solomon 1987) | best of 12 settings (μ = 1, λ ∈ {1, 2}, α1 ∈ {0, 0.5, 1}; farthest or earliest-deadline seed customer) |

## 4. Results — fair rerun, test split (320 instances), 5 seeds, % above best-known

### Long limit (0.3 s per customer)

| Set | PATH | HGS (GA) | ILS | SA | CP-SAT (ws) | OR-Tools | GNN |
|---|---|---|---|---|---|---|---|
| Solomon | **0.013** | 0.020 | 0.082 | 0.046 | 0.088 | 1.34 | 10.3 |
| GH200 | **0.062** | 0.063 | 0.187 | 0.123 | 0.199 | 4.56 | 19.6 |
| GH400 | **0.339** | 0.356 | 0.523 | 0.383 | 0.545 | 11.6 | 28.8 |
| GH600 | **0.594** | 0.806 | 0.835 | 0.625 | 0.865 | 15.8 | 34.1 |
| GH800 | **0.782** | 1.193 | 0.998 | 0.789 | 1.046 | 15.3 | 39.5 |
| GH1000 | **0.938** | 1.859 | 1.262 | 0.947 | 1.310 | 17.6 | 41.3 |
| **All** | **0.460** | 0.725 | 0.655 | 0.491 | 0.683 | 11.2 | 29.2 |

### Short limit (0.06 s per customer)

| Set | PATH | HGS (GA) | ILS | SA | CP-SAT (ws) | OR-Tools | GNN | I1 |
|---|---|---|---|---|---|---|---|---|
| Solomon | **0.037** | 0.067 | 0.191 | 0.145 | 0.201 | 3.14 | 12.0 | 28.9 |
| GH200 | **0.180** | 0.193 | 0.416 | 0.302 | 0.422 | 7.62 | 20.5 | 40.3 |
| GH400 | 0.796 | 0.861 | 0.912 | **0.697** | 0.959 | 13.8 | 29.2 | 42.7 |
| GH600 | 1.099 | 2.44 (3 no sol.) | 1.381 | **1.098** | 1.460 | 20.4 | 34.2 | 41.3 |
| GH800 | **1.353** | 3.43 (10 no sol.) | 1.613 | 1.376 | 1.734 | 35.6 | 39.5 | 39.6 |
| GH1000 | **1.679** | 4.67 (13 no sol.) | 2.029 | 1.692 | 2.121 | 44.1 | 41.3 | 36.9 |
| **All** | **0.867** | 1.94 (26 no sol.) | 1.102 | 0.894 | 1.161 | 21.0 | 29.7 | 38.4 |

### By class (all sizes)

| Class | Long: PATH | HGS | SA | ILS | Short: PATH | HGS | SA | ILS |
|---|---|---|---|---|---|---|---|---|
| C1 | **0.223** | 0.320 | 0.252 | 0.256 | **0.398** | 0.800 | 0.440 | 0.527 |
| C2 | 0.277 | **0.090** | 0.274 | 0.660 | 0.738 | **0.678** | 0.794 | 1.228 |
| R1 | **0.659** | 1.311 | 0.702 | 0.775 | **1.261** | 2.552 | 1.274 | 1.449 |
| R2 | **0.418** | 0.795 | 0.423 | 0.712 | 0.767 | 2.641 | **0.745** | 0.970 |
| RC1 | **0.728** | 1.175 | 0.794 | 0.858 | **1.309** | 2.631 | 1.349 | 1.478 |
| RC2 | **0.446** | 0.616 | 0.492 | 0.662 | **0.717** | 2.326 | 0.751 | 0.949 |

### PATH vs each method — instances better / worse / tie (Wilcoxon p, per-instance seed means)

| vs | Long, all 320 | Short, all 320 | Sets where it is not significant (p ≥ 0.05) |
|---|---|---|---|
| HGS | 185 / 63 / 72, p = 8e-16 | 218 / 56 / 42, p = 2e-27 | long: GH200 (p = 0.72), GH400 (0.057); short: GH200 (0.19) |
| ILS | 219 / 44 / 57, p = 9e-33 | 227 / 56 / 37, p = 9e-26 | short: GH400 (0.27) |
| SA | 166 / 95 / 59, p = 2e-5 | 168 / 115 / 37, p = 0.038 | long: GH400 (0.07), GH800 (0.45), GH1000 (0.36); short: GH400 (SA ahead, 23 / 28, p = 0.055), GH600–GH1000 (0.44 / 0.95 / 0.44) |
| CP-SAT | 230 / 35 / 55, p = 2e-37 | 236 / 46 / 38, p = 1e-31 | short: GH400 (0.081) |
| OR-Tools | 306 / 0 / 14 | 309 / 0 / 11 | — |
| GNN | 320 / 0 / 0 | 320 / 0 / 0 | — |

**Reading.**
- **Overall:** PATH has the lowest mean in every set at the long limit, and overall at both limits. It is significantly better than every method over all 320 instances, at both limits.
- **Where PATH does not lead:**
  - **HGS** is better on the C2 class at both limits.
  - **SA** is level with PATH on 600–1000 customers. It is slightly ahead on GH400 at the short limit (not significant) and on R2 at the short limit.
- **HGS failures:** HGS finds no feasible solution in 26 short-limit runs at n ≥ 600.
- **Constructive and learned methods:** CP-SAT (warm-started) tracks ILS. OR-Tools, the GNN and I1 are far behind.

## 5. Tuning history (dev split only) and earlier runs

| Round | What was decided |
|---|---|
| 1 | PATH v5/v6 region shapes, adaptive share, region size, master share; CP-SAT warm-start share; OR-Tools first-solution strategy |
| 2 | PATH v6: harvest routes only from accepted moves (route harvesting cost 13–16% of ILS iterations; this cut it to 1–6%) |
| 3 | PATH on the HGS engine (route bank from every offspring, masters inject into the population) — strong for n ≤ 600 |
| 4–5 | SA cooling schedules (8 tried); PATH with SA acceptance (not better than SA at that stage) |
| 6–7 | PATH v7 for n ≥ 600: SA engine, late harvesting and late masters, regions ≥ 4 routes / ≤ 200 customers — beat same-load SA on dev (long: 13 / 1 / 4, p = 0.007) |
| 8 | 5 seeds, n ≤ 400: the HGS engine is best at the short limit (0.140 vs HGS 0.174, SA 0.286) |
| 9 | n ≤ 400 at the long limit: masters from 50% of the time with a 5% share (GH400 0.073 vs HGS 0.080) |

**Earlier full runs** (kept in `run_archives/history_runs.tar.xz`):
- The first full run used PATH v6 at n ≥ 600 and ran partly while another user loaded energy1. SA and GNN runs made under that load were discarded (`runs_contaminated/`); old PATH results are in `runs_old_path/`.
- A bug (a variable read before assignment) crashed 152 dev and 15 test PATH jobs during round 6. It was fixed, and every affected run was redone.
- The fair rerun reported above replaces all earlier tables.

## 6. Files

```text
code/vrp_methods.py      PATH (ILS/SA engine), PyVRP ILS, SA, CP-SAT (warm-started arc model), OR-Tools, Solomon I1, feasibility checker
code/path_hgs_worker.py  PATH on the HGS engine (runs in a PyVRP 0.11.3 environment)
code/hgs_worker.py       PyVRP-HGS baseline (PyVRP 0.11.3)
code/gnn_worker.py       GNN inference (RL4CO POMO, CPU, 1 thread)
code/vrp_run.py          runner: python vrp_run.py <method> <set> <class> <seed> <short|long> <dev|test|all> <cfg.json> [outroot]
code/vrp_queue.py        load-gated job queue (STOP file, per-instance resume, other-user gating)
code/make_*.py           job lists for dev rounds 1–9, the first full run and the fair rerun (make_fair.py)
code/vrp_analyze.py      tables + Wilcoxon   (VRP_RUNS=<runs dir> python vrp_analyze.py full test)
code/export_csv.py       per-run and per-instance CSV export
cfg/                     vrp_final.json (final configs), dev_*.json (every dev variant), jobs_fair*.json
gnn/                     train_gnn_vrptw.py (Solomon-like generator + POMO training), gnn_n100.ckpt, gnn_n200.ckpt
results/results_fair_test.txt          full analysis output of the fair rerun
results/per_run.csv                    every fair-rerun run: method, set, class, instance, split, budget, seed, cost, BKS, gap, routes, time, check, load, PATH engine
results/per_instance_seed_mean_gap.csv one row per instance x budget, seed-mean gap of all 8 methods
results/load_summary.txt               mean / max 1-minute load per method, budget and machine
run_archives/fair_runs.tar.xz          raw jsonl of the fair rerun (with best-so-far traces)
run_archives/dev_runs*.tar.xz          all dev rounds
run_archives/history_runs.tar.xz       first full run, old PATH results, discarded contaminated runs
```

**Environments:**
- PyVRP 0.14.1 + OR-Tools 9.15 (main venv).
- PyVRP 0.11.3 + OR-Tools (HGS venv).
- PyTorch 2.15 + RL4CO 0.7 (GNN).
