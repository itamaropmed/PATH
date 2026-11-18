"""Fair rerun: all methods interleaved job by job (same machine, same load), 5 seeds, both budgets, all instances,
results to runs_fair/. usage: make_fair.py <tag> <set,set,...>"""
import json, os, sys
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw'); CF = ROOT + '/cfg/vrp_final.json'; OUT = ROOT + '/runs_fair'
tag, sets = sys.argv[1], sys.argv[2].split(',')
M = ['path', 'hgs', 'pyvrp', 'sa', 'cpsat', 'ortools', 'gnn']
jobs = []
for st in sets:
    for cls in ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']:
        jobs.append(['i1', st, cls, 0, 'short', 'all', CF, OUT])
for budget in ['long', 'short']:
    for st in sets:
        for cls in ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']:
            for seed in range(5):
                for m in M:
                    jobs.append([m, st, cls, seed, budget, 'all', CF, OUT])
json.dump(jobs, open(f'{ROOT}/cfg/jobs_{tag}.json', 'w')); print(tag, len(jobs))
