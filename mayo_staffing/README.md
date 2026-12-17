# Mayo CT staffing study

PATH on Opmed's Mayo Clinic CT technologist staffing problem, compared with the production staff-rostering
engine (Hexaly, `svc-algo-optimizations/staff_rostering_optimization`). Set up 2026-12-15 from the I/O that
Benjy Wexler assembled, next to the Reuth and Beit Loewenstein studies.

**No staff data is in git.** The real input, output and Excels stay on energy2 under `data/` (owner-only).
The repository copy of this folder holds code, docs and a fully synthetic example only.

## Layout

| Path | Contents | In git |
|---|---|---|
| `docs/01_sources.md` | Where every input, rule and piece of code came from | yes |
| `docs/02_problem.md` | The problem: horizon, shifts, staff, skills, numbers | yes |
| `docs/03_rules.md` | Every rule: hard/soft, how the input sets it, whether this run has it | yes |
| `docs/04_baseline.md` | The production engine, its lexicographic objectives, how to reproduce and score | yes |
| `docs/08_discovery_guide.md` | What the Discovery & Scheduler Guide and the CT workbook change for the model | yes |
| `docs/05_path_plan.md` | PATH model: blocks, paths, hyperedges, generators, comparison protocol | yes |
| `docs/06_notion.md` | What the Notion requirement pages add (read in the Notion app) | yes |
| `docs/07_path_results.md` | PATH vs production: results, convergence, method, caveats, how to reproduce | yes |
| `tools/prod_run.py` | Production engine on a Gen2 input, with time / seed / threads, objective vector and progress trace | yes |
| `tools/prod_score.py` | Score any Gen2 schedule with the production objective vector, without searching | yes |
| `tools/validate.py` | Independent hard-rule check and coverage, no Hexaly needed | yes |
| `tools/make_synthetic.py` | Synthetic Gen2 input with the same schema and rule types | yes |
| `tools/hx_export.py` | Export production's built Hexaly model as a flat expression graph | yes |
| `tools/hx_cpsat.py` | Evaluate the exported model; translate a neighbourhood of it to CP-SAT | yes |
| `tools/hx_lns.py`, `tools/hx_path.py` | PATH on the exported model: parallel CP-SAT neighbourhoods, checked merges | yes |
| `tools/hx_bound.py`, `tools/coverage_bound.py` | Bounds on unfilled shifts (exact model; hand-written relaxation) | yes |
| `tools/hx_inspect.py`, `tools/dump_prepared.py` | Inspect production's Hexaly model and prepared input | yes |
| `path/` | PATH with production-engine candidates: window builder, hypergraph master, driver | yes |
| `examples/synthetic_2w.json` | Generated synthetic input (2 weeks, 16 staff) | yes |
| `docker/` | Dockerfile mirroring production main 2591c0c, exact public pins | yes |
| `code/py.sh` | Run any script inside the production image with this folder at `/study` | yes |
| `code/svc-algo-optimizations/` (+ `.bundle`) | Algo repo at main 2591c0c | no |
| `code/pkgs/` | pkg-models 8.5.0, opmed-utils 1.4.8, service-utils 1.6.2, logging-utils 1.1.2 (uv.lock pins) | no |
| `code/yharel-poc/` | Yonatan Harel's PoC (Mayo code in `mayo_radio/`; other clients' data removed) | no |
| `data/raw/` | Benjy's 8 files: Gen2 input/output JSON, readable xlsx, Yonatan's 4 Excels | no |
| `runs/` | Our runs: `prod/` baseline, `path/` PATH with engine candidates, `hx/` exported model and CP-SAT PATH | no |

## Quick start on energy2

```bash
cd ~/studies/mayo_staffing
docker build -f docker/Dockerfile -t mayo-staffing-algo:2591c0c .
python3 tools/validate.py --input data/raw/ukg_poc_input_24w.json --schedule data/raw/ukg_poc_output_24w.json
code/py.sh tools/prod_score.py --input data/raw/ukg_poc_input_24w.json --schedule data/raw/ukg_poc_output_24w.json \
  --out runs/prod/benjy_output_score.json
CPUS=16 nohup code/py.sh tools/prod_run.py --input data/raw/ukg_poc_input_24w.json --out runs/prod/t300-s0 \
  --time 300 --seed 0 --threads 16 > runs/prod/t300-s0.log 2>&1 &
```

The Hexaly license is mounted from `~/.hexaly/license.dat` at run time (`HEXALY_LICENSE_FILE` overrides it).
