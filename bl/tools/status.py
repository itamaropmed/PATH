"""Status of BL CP-SAT runs: best final-phase objective over time.

Usage: python3 tools/status.py [runs/cpsat]
"""
import glob
import json
import os
import re
import sys

folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..', 'runs', 'cpsat')
minutes = (5, 15, 30, 60, 90, 120)
print(f"{'run':10}{'state':>7}{'best':>8}{'bound':>8}" + ''.join(f'{str(m) + "m":>8}' for m in minutes))


def cores(path):
    return int(re.search(r'c(\d+)-', os.path.basename(path)).group(1))


for d in sorted(glob.glob(os.path.join(folder, 'c*-s*')), key=lambda p: (cores(p), p)):
    log = os.path.join(d, 'progress.log')
    if not os.path.isdir(d) or not os.path.exists(log):
        continue
    points, last = [], 0.0
    for line in open(log):
        t = re.match(r'\s*([\d.]+)s', line)
        if t:
            last = float(t.group(1))
        m = re.match(r'\s*([\d.]+)s phase (\d+): objective ([\d.]+)', line)
        if m:
            points.append((float(m.group(1)), int(m.group(2)), float(m.group(3))))
    final_phase = max((p for _, p, _ in points), default=None)
    weighted = [(t, o) for t, p, o in points if p == final_phase and p >= 2]
    res = os.path.join(d, 'result.json')
    r = json.load(open(res)) if os.path.exists(res) else None
    best = min((o for _, o in weighted), default=0)
    state = 'done' if r else f'{last / 60:.0f}m'
    row = f"{os.path.basename(d):10}{state:>7}{best:>8.0f}{((r or {}).get('final_bound') or 0):>8.0f}"
    for mm in minutes:
        v = [o for t, o in weighted if t <= mm * 60]
        row += f'{min(v):>8.0f}' if v and (r or mm * 60 <= last) else f"{'':>8}"
    print(row)
