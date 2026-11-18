"""Export VRPTW runs to CSV (no traces): per-run rows and a per-instance table of seed-mean gaps.
usage: export_csv.py <runs_root> <out_dir>"""
import sys, os, json, glob, csv, collections, numpy as np
root, out = sys.argv[1], sys.argv[2]; os.makedirs(out, exist_ok=True)
F = ['method', 'set', 'cls', 'inst', 'split', 'n', 'budget', 'T', 'seed', 'cost', 'bks', 'gap', 'nroutes', 'time', 'check', 'load1', 'engine']
rows = []
for f in sorted(glob.glob(f'{root}/*/*/*.jsonl')):
    for line in open(f):
        try: j = json.loads(line)
        except Exception: continue
        b = 'short' if abs(j['T'] - 0.06 * j['n']) < 1e-6 else ('long' if abs(j['T'] - 0.3 * j['n']) < 1e-6 else str(j['T']))
        rows.append(dict(method=j['method'], set=j['set'], cls=j['cls'], inst=j['inst'], split=j['split'], n=j['n'], budget=b,
                         T=j['T'], seed=j['seed'], cost=j['cost'], bks=j['bks'],
                         gap=None if j['gap'] is None else round(j['gap'], 4), nroutes=j['nroutes'], time=j['time'],
                         check=j['check'], load1=j.get('load1'), engine=(j.get('info') or {}).get('engine')))
rows.sort(key=lambda r: (r['set'], r['inst'], r['budget'], r['method'], r['seed']))
with open(f'{out}/per_run.csv', 'w', newline='') as fo:
    w = csv.DictWriter(fo, fieldnames=F); w.writeheader(); w.writerows(rows)
M = ['path', 'hgs', 'pyvrp', 'sa', 'cpsat', 'ortools', 'gnn', 'i1']
g = collections.defaultdict(list); meta = {}
for r in rows:
    k = (r['set'], r['cls'], r['inst'], r['split'], r['budget'] if r['method'] != 'i1' else '*')
    meta[(r['set'], r['inst'])] = (r['cls'], r['split'])
    if r['gap'] is not None: g[(r['set'], r['inst'], r['budget'], r['method'])].append(r['gap'])
    else: g.setdefault((r['set'], r['inst'], r['budget'], r['method'] + '_fail'), []).append(1)
with open(f'{out}/per_instance_seed_mean_gap.csv', 'w', newline='') as fo:
    w = csv.writer(fo); w.writerow(['set', 'cls', 'inst', 'split', 'budget'] + M + ['failed_runs'])
    for (st, inst), (cls, sp) in sorted(meta.items()):
        for b in ['short', 'long']:
            vals = []
            for m in M:
                v = g.get((st, inst, 'short' if m == 'i1' else b, m))
                vals.append('' if not v else round(float(np.mean(v)), 4))
            fails = sum(len(v) for k, v in g.items() if k[0] == st and k[1] == inst and k[2] == b and k[3].endswith('_fail'))
            w.writerow([st, cls, inst, sp, b] + vals + [fails])
print(len(rows), 'runs exported')
