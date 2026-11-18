import sys, os, json, subprocess
import vrplib, vrp_methods as M
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw')
T = float(sys.argv[2]); f = os.path.join(ROOT, 'inst/VRPTW', sys.argv[1])
P = M.load(f); bks = round(vrplib.read_solution(f[:-4] + '.sol')['cost'] * 10)
for m in sys.argv[3].split(','):
    if m == 'hgs':
        out = subprocess.run([ROOT + '/venv_hgs/bin/python', ROOT + '/code/hgs_worker.py', f, str(T), '0'], capture_output=True, text=True)
        j = json.loads(out.stdout.strip().splitlines()[-1]); r, t, info, tr = j['routes'], j['time'], {}, j['trace']
    else:
        cfg = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}
        r, t, info, tr = M.METHODS[m](P, T, seed=0, cfg=cfg.get(m, {}))
    c = M.sol_cost(P, r) if r else None
    print(m, 'cost', c, 'gap %.3f' % (100 * (c - bks) / bks) if c else None, 'chk', M.check(P, r) if r else 'nosol', 't %.1f' % t, 'trace', tr[:2], tr[-1:] if tr else None, {k: v for k, v in info.items()}, flush=True)
