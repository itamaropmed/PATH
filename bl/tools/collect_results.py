"""Collect BL run results into CSV tables that carry no patient data (objectives, billable days, times only).

Usage: python3 tools/collect_results.py OUT_DIR RUN_DIR [RUN_DIR ...]
Writes OUT_DIR/runs.csv (one row per run) and OUT_DIR/traces_best_by_minute.csv (best objective per minute).
Understands production CP-SAT runs (progress.log with 'phase N: objective X') and PATH-BL runs
(progress.log with '[weighted] objective X, billable Y').
"""
import csv
import json
import os
import re
import sys

out, dirs = sys.argv[1], sys.argv[2:]
os.makedirs(out, exist_ok=True)
runs, traces = [], []
for d in dirs:
    log = os.path.join(d, 'progress.log')
    if not os.path.exists(log):
        continue
    name = os.path.relpath(d, os.path.dirname(os.path.dirname(os.path.abspath(d))))
    pts, final_phase = [], None
    for line in open(log):
        m = re.match(r'\s*([\d.]+)s phase (\d+): objective ([\d.]+)', line)
        if m:
            pts.append((float(m.group(1)), float(m.group(3)), None, int(m.group(2))))
            continue
        m = re.match(r'\s*([\d.]+)s .*\[weighted\]:? objective ([\d.]+), billable (\d+)', line)
        if m:
            pts.append((float(m.group(1)), float(m.group(2)), int(m.group(3)), None))
    if any(p[3] is not None for p in pts):
        final_phase = max(p[3] for p in pts if p[3] is not None)
        pts = [p for p in pts if p[3] == final_phase]
    if not pts:
        continue
    method = 'cpsat' if final_phase is not None else 'path-bl'
    res = {}
    if os.path.exists(os.path.join(d, 'result.json')):
        res = json.load(open(os.path.join(d, 'result.json')))
    best = min(pts, key=lambda p: p[1])
    row = {'run': name, 'method': method, 'final': best[1], 'billable': best[2] if best[2] is not None else '',
           'cpsat_bound': res.get('final_bound', '')}
    for mm in (5, 10, 15, 20, 30, 45, 60, 90, 120):
        v = [o for t, o, *_ in pts if t <= mm * 60]
        row[f'best_{mm}m'] = min(v) if v else ''
    runs.append(row)
    for mm in range(1, 121):
        v = [o for t, o, *_ in pts if t <= mm * 60]
        if v:
            traces.append({'run': name, 'minute': mm, 'best': min(v)})
for fname, rows in (('runs.csv', runs), ('traces_best_by_minute.csv', traces)):
    if rows:
        with open(os.path.join(out, fname), 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
print(f'{len(runs)} runs -> {out}')
