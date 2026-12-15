# PATH — Opmed rehab scheduling (Reuth, Beit Loewenstein) and public benchmarks

PATH (pathway hypergraph search) applied to Opmed's production rehab scheduler (CP-SAT, `svc-algo-optimizations`)
on two clients: **Reuth** and **Beit Loewenstein (BL)**. Code, models, rules, docs, results, and a schedule viewer.

**No patient data is in this repository.** Real inputs, outputs, raw client exports and schedules stay on the
servers and in S3 (see "Where the data lives"). The only data here is the GUI's fully synthetic example.

## Layout

```text
reuth/                 Reuth study (Oct 2026): PATH vs production CP-SAT, core scaling 16-256, bound
  REPORT.md            full report: method, results, bound (3871.67), reproduction
  code/                Dockerfile mirroring production (main 83f41f9), path/ (PATH runner, master, generators,
                       column-generation bound, export), status/compare scripts
  docs/                Reuth rules, Reuth<->BL rules map, onboarding notes
  results/, figures/   summary tables, traces, bound history, KPI comparison, plots
bl/                    Beit Loewenstein study (Nov 2026)
  docs/                01 access & data, 02 problem & rules, 03 what runs today, 04 sources, 05 plan,
                       06 rules & validation index, 07 PATH-BL design and results
  code/path/           PATH-BL: week.py (exact patient-week decomposition), coupling.py, lns.py, lns_async.py,
                       pathbl.py (async LNS + pathway generation + hypergraph masters), breakdown.py (objective
                       by term), billable_ub.py / billable_226.py (billable-days bound and proof),
                       week_bound.py / lagrange.py (lower bounds), plus Nitzan's exp/path-study-bl modules
  code/py.sh           run any module in the production image with the study folder mounted
  tools/               prod_cpsat.py (production CP-SAT with seed/cores/progress), run_cpsat.sh, status
                       scripts, collect_results.py, the models 7.6.1->7.8.0 patch used to build the image
  docker/              Dockerfile + exact uv.lock pins of production main dbf902e
  results/             per-run tables (no patient data): energy1 = production CP-SAT 16-256 cores and PATH-BL
                       16-core seeds; energy2 = PATH-BL 64-core runs
mayo_staffing/         Mayo Clinic CT staffing study (Dec 2026): production staff-rostering engine (Hexaly) baseline,
                       docs 01-05 (sources, problem, rules, baseline, PATH plan), tools/ prod_run.py, prod_score.py
                       (production objective vector for any schedule), validate.py, make_synthetic.py; synthetic
                       example only, no staff data
benchmarks_psplib_mmlib/  PATH vs Hartmann GA, CP-SAT, Chuffed, SA, GNN, priority rules on PSPLIB J30-J120 and
                       MMLIB50/100: code, configs, models, reference optima/BKS, results, all runs (README.md inside)
benchmarks_vrptw/      PATH vs PyVRP-HGS, PyVRP-ILS, SA, CP-SAT, OR-Tools, GNN, Solomon I1 on Solomon + GH200-GH1000
                       (all classes), fair rerun: code, configs, GNN models, per-run CSV, all runs (README.md inside)
gui/                   index.html: schedule viewer (input -> output): KPIs, Gantt by therapist / by patient,
                       input tables, KPI report; example/ = synthetic BL export, input.json, output.json
```

## Viewer

```bash
cd gui && python3 -m http.server 8000   # then open http://localhost:8000 and click "Load synthetic example"
```
Or open `gui/index.html` and pick any `input.json` (RehabilitationInput) and `output.json`
(RehabilitationResponse). Everything runs in the browser.

![viewer](gui/screenshot.png)

## Headline results

**Reuth** (week of Oct 28, objective, lower is better): production 4080; PATH 3929 best (256 cores), PATH beats
CP-SAT at every core count 16-256; column-generation lower bound 3871.67 (gap 1.5%). See `reuth/REPORT.md`.

**Beit Loewenstein** (week of Oct 19, 92 patients, 49 therapists):

| Method | Cores | Billable days | Objective |
|---|---|---|---|
| Production CP-SAT, 5 seeds, 2 h | 16 | 217-221 | 20,231-20,639 |
| Production CP-SAT, 2 h | 128 | 220 | 19,910 |
| Nitzan's PATH (exp/path-study-bl), 8 seeds, 2 h | 16 | 218-224 | 19,310-19,559 |
| PATH-BL async LNS, 5 seeds, 2 h, from scratch | 16 | 222-225 | 19,616-19,947 (beats CP-SAT's 2 h best within 15-25 min) |
| PATH-BL with masters, from scratch | 64 | 224 | 19,500 at 13 min, 19,360 final |
| PATH-BL polishing | 64-120 | 225 | **18,943** (best known) |

Billable days: the per-patient maxima sum to 226 and CP-SAT found a schedule with 226, so **226 is the proven
maximum**. Weighted-objective lower bound so far: CP-SAT's 17,092. Details in `bl/docs/07_path_bl.md`.

## Where the data lives (not in this repo)

- BL raw export: `s3://opmed-raw-data-il/clalit/IN/rehab/IN/` (prod account)
- BL converted inputs/outputs: `s3://opmed-history-reports-dev/historical_runs/beit-loewenstein/` (dev-US)
- Reuth inputs/outputs: `s3://opmed-history-reports-prod-il/historical_runs/reut-users/`
- Working copies and every run: energy2 / energy1 `~/studies/reuth`, `~/studies/bl` (owner-only)

## Running

Build the production image (`bl/docker/Dockerfile`, context = a folder holding `code/svc-algo-optimizations` at
the pinned commit and `code/pkgs/` with the four Opmed packages), then e.g.:

```bash
code/py.sh --cpus 16 -m path.pathbl data/<input>.json none runs/pathbl/c16-s0 --procs 15 --seconds 7200 --seed 0
code/py.sh -m path.breakdown data/<input>.json runs/pathbl/c16-s0/schedule.json   # objective by term
```


## Update 16 Nov 2026: BL with the over-cap rule (AL-1233)
- PATH beats production CP-SAT on equal cores: 16 cores mean 17,954-17,998 vs 18,289; 64 cores 17,460 vs 18,229.
- 256 total billable days at 230 capped (production 254, previous best 255), polished to 17,253.
- Billable upper bound 258 from a relaxation of the production model (two solvers agree); LP bound 264 certified
  without a solver. Optimum in [256, 258].
- Details: `bl/results/overcap/README.md`, `bl/docs/08_path_overcap_notes.md`, `bl/docs/09_billable_upper_bound_258.md`.

## Public benchmarks (Nov 2026)

Test split, 5 seeds per method, % above the reference (lower is better). Full details, every configuration and every
run are in each folder's README.

| Benchmark | Protocol | PATH | Best other method |
|---|---|---|---|
| PSPLIB J120 | 50k schedules | **32.19** | CP-SAT 34.45, Hartmann GA 34.58 |
| PSPLIB J120 | 60 s, 1 core | **31.61** | SA 33.12 |
| MMLIB100 | 50k schedules | **5.56** | Hartmann GA 6.53 |
| MMLIB100 | 60 s, 1 core | **1.96** | CP-SAT 2.44 |
| VRPTW, all 320 test instances | 0.3 s / customer | **0.460** | SA 0.491, ILS 0.655, HGS 0.725 |
| VRPTW, all 320 test instances | 0.06 s / customer | **0.867** | SA 0.894, ILS 1.102 |

Exceptions (ties or losses) are listed in `benchmarks_psplib_mmlib/README.md` and `benchmarks_vrptw/README.md`.
