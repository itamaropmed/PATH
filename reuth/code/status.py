"""Status of the Reuth runs in a folder: best objective, time to targets, objective over time, saved-output check.
Usage: python3 ~/studies/reuth/runs/status.py [folder ...]   (default: scale and bench256 next to this file)
"""
import glob
import json
import os
import re
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
targets = (4080, 4072, 3978)
times = (5, 15, 30, 60, 90, 120)
BOUND = 3871.7
folders = sys.argv[1:] or [os.path.join(here, f) for f in ('scale', 'bench256')]
print(f"{'run':16}{'state':>9}{'best':>7}{'gap':>7}" + ''.join(f'{"<=" + str(t):>8}' for t in targets)
      + ''.join(f'{str(m) + "m":>7}' for m in times) + '  saved')
for folder in folders:
    for d in sorted(glob.glob(os.path.join(folder, '*-s[0-9]'))):
        log = os.path.join(d, 'progress.log')
        if not os.path.isdir(d) or not os.path.exists(log):
            continue
        pts = []
        last = 0.0
        for line in open(log):
            t = re.match(r'\s*([\d.]+)s', line)
            if t:
                last = float(t.group(1))
            m = re.match(r'\s*([\d.]+)s (.+?): objective ([\d.]+)', line)
            if m:
                pts.append((float(m.group(1)), float(m.group(3))))
        res = os.path.join(d, 'result.json')
        if os.path.exists(res):
            r = json.load(open(res))
            state = 'done'
            s = r.get('saved', {})
            saved = f"feasible={s.get('feasible')}" if s else '-'
        else:
            state = '%.0fm' % ((time.time() - os.path.getctime(os.path.join(d, 'input.json'))) / 60) \
                if os.path.exists(os.path.join(d, 'input.json')) else 'run'
            saved = ''
        now_el = 0.0 if state == 'done' or not state.endswith('m') else float(state[:-1]) * 60
        best = min((o for _, o in pts), default=None)
        row = f"{os.path.basename(d):16}{state:>9}{(best or 0):>7.0f}"
        row += f"{(best - BOUND) / best:>7.1%}" if best else f"{'':>7}"
        for tg in targets:
            h = next((t for t, o in pts if o <= tg), None)
            row += f"{'-' if h is None else '%.0fm' % (h / 60):>8}"
        for mnt in times:
            v = [o for t, o in pts if t <= mnt * 60]
            row += f"{min(v):>7.0f}" if v and (state == 'done' or mnt * 60 <= max(last, now_el)) else f"{'':>7}"
        print(row + '  ' + saved)
