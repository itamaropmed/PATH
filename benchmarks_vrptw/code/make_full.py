"""Full benchmark jobs: every method x 5 seeds x 2 budgets x (6 sets x 6 classes), all instances (dev flagged, test reported).
Methods are interleaved job by job so every method sees the same machine load."""
import json, os
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw')
CF = ROOT + '/cfg/vrp_final.json'
jobs = []
for budget in ['long', 'short']:
    for st in ['gh1000', 'gh800', 'gh600', 'gh400', 'gh200', 'sol']:
        for cls in ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']:
            for seed in range(5):
                for m in ['path', 'hgs', 'pyvrp', 'cpsat', 'ortools']:
                    jobs.append([m, st, cls, seed, budget, 'all', CF, ''])
for st in ['gh1000', 'gh800', 'gh600', 'gh400', 'gh200', 'sol']:
    for cls in ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']:
        jobs.insert(0, ['i1', st, cls, 0, 'short', 'all', CF, ''])
json.dump(jobs, open(ROOT + '/cfg/jobs_full.json', 'w'))
print(len(jobs))
