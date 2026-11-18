import json, os
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw'); CF = ROOT + '/cfg/vrp_final.json'; jobs = []
for budget in ['long', 'short']:
    for st in ['gh1000', 'gh800', 'gh600', 'gh400', 'gh200', 'sol']:
        for cls in ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']:
            for seed in range(5):
                jobs.append(['gnn', st, cls, seed, budget, 'all', CF, ''])
json.dump(jobs, open(ROOT + '/cfg/jobs_gnn.json', 'w')); print(len(jobs))
