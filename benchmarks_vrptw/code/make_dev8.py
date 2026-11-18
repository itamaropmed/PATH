"""Dev round 8: PATH engine for n <= 400 (Solomon, GH200, GH400), 5 seeds, both budgets, dev split only."""
import json, os
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw')
v7 = json.load(open(ROOT + '/cfg/vrp_final.json'))['path']['ils']
V = {'r_hgsP': ('pathh', {'region': 'mix', 'adapt': True, 'master_share': 0.10}),
     'r_saP': ('path', v7),
     'r_saP_early': ('path', dict(v7, first_master=0.4, harvest_start=0.3)),
     'r_sa': ('sa', {'a0': 3.0, 'a1': 0.03}),
     'r_hgs': ('hgs', {})}
jobs = []
for budget in ['long', 'short']:
    for st in ['gh400', 'gh200', 'sol']:
        for cls in ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']:
            for seed in range(5):
                for v, (m, cfg) in V.items():
                    cf = f'{ROOT}/cfg/dev_{v}.json'; json.dump({m: cfg}, open(cf, 'w'))
                    jobs.append([m, st, cls, seed, budget, 'dev', cf, f'{ROOT}/runs_dev/{v}'])
json.dump(jobs, open(ROOT + '/cfg/jobs_dev8.json', 'w')); print(len(jobs))
