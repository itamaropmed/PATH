Reuth rehab scheduling - PATH study (week of 28 Oct 2026, Ramat Gan)

Start with REPORT.md: the problem, Opmed's model, the full PATH formulation, the lower bound,
every experiment and result, and all locations.

This zip (no patient-level data):
  REPORT.md        the full write-up
  figures/         objective over time, final objective by cores, bound convergence
  results/         summary.csv (every run), traces_best_by_minute.csv, path_new_best_sources.csv,
                   bound_history.csv, output_kpis_vs_production.csv
  code/path/       PATH, CP-SAT baseline, bound, export (identical to the server copy)
  code/            Dockerfile, requirements-public.txt, pyrun.sh, compare.py, status.py
  docs/            reuth_rules.md

The complete package (input.json, production output, and every run's schedule.json, output.json,
feasibility.json, result.json, progress.log and pathway pool) is on energy2:
  ~/studies/reuth/package/reuth_path_study.zip   (58 MB)
Download it to your Mac (VPN on):
  scp energy2:studies/reuth/package/reuth_path_study.zip ~/Downloads/
