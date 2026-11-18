import json, os
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw')
base = {'region': 'mix', 'adapt': True, 'master_share': 0.10}
V = {'t_late50': dict(base, first_master=0.5),
     't_late50_s05': dict(base, first_master=0.5, master_share=0.05, share_min=0.01),
     't_rr4_late50': dict(base, first_master=0.5, region_min_routes=4, region_max=200)}
jobs = []
for st in ['gh400', 'gh200', 'sol']:
    for cls in ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']:
        for seed in range(5):
            for v, cfg in V.items():
                cf = f'{ROOT}/cfg/dev_{v}.json'; json.dump({'pathh': cfg}, open(cf, 'w'))
                jobs.append(['pathh', st, cls, seed, 'long', 'dev', cf, f'{ROOT}/runs_dev/{v}'])
json.dump(jobs, open(ROOT + '/cfg/jobs_dev9.json', 'w')); print(len(jobs))
