"""Progress of PATH-BL runs: best objective and billable days at fixed minutes, last activity.

Usage: python3 tools/path_status.py [run_dir ...]   (default: every run under runs/path*/ and runs/lns/)
Each run_dir holds the runner's progress.log.
"""
import glob
import os
import re
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
dirs = sys.argv[1:] or sorted(glob.glob(os.path.join(here, '..', 'runs', 'path*', '*'))
                              + glob.glob(os.path.join(here, '..', 'runs', 'lns', '*')))
minutes = (5, 10, 15, 20, 30, 45, 60, 90, 120)
print(f"{'run':24}{'state':>7}{'best':>8}{'bill':>5}" + ''.join(f'{str(m) + "m":>8}' for m in minutes))
for d in dirs:
    log = os.path.join(d, 'progress.log')
    if not os.path.isdir(d) or not os.path.exists(log):
        continue
    pts, last, done = [], 0.0, False
    for line in open(log):
        t = re.match(r'\s*([\d.]+)s', line)
        if t:
            last = float(t.group(1))
        m = re.match(r'\s*([\d.]+)s .*\[weighted\]:? objective ([\d.]+), billable (\d+)', line) or \
            re.match(r'\s*([\d.]+)s round \d+ \[weighted\]: objective ([\d.]+), billable (\d+)', line)
        if m:
            pts.append((float(m.group(1)), float(m.group(2)), int(m.group(3))))
        done = done or ' done:' in line
    if not pts:
        continue
    best = min(pts, key=lambda p: p[1])
    idle = time.time() - os.path.getmtime(log)
    state = 'done' if done else (f'{last / 60:.0f}m' if idle < 600 else 'dead?')
    row = f'{os.path.relpath(d, os.path.join(here, "..", "runs")):24}{state:>7}{best[1]:>8.0f}{best[2]:>5}'
    for mm in minutes:
        v = [o for t, o, _ in pts if t <= mm * 60]
        row += f'{min(v):>8.0f}' if v and (done or mm * 60 <= last) else f"{'':>8}"
    print(row)
