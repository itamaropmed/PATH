"""Dev-split tuning grid: every variant x 3 seeds x 2 budgets x 36 dev instances (one job per set/class)."""
import json, os, itertools
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw')
V2 = {
  'p6_acc_mixad': dict(harvest='acc', region='mix', adapt=True),
  'p6_acc_cen05': dict(harvest='acc', master_share=0.05),
  'p6_acc_mix05': dict(harvest='acc', region='mix', master_share=0.05),
  'p6_acc_mixad_lo': dict(harvest='acc', region='mix', adapt=True, master_share=0.05, share_min=0.01),
  'p6_acc_v5': dict(harvest='acc'),
  'b2_pyvrp': {},
}
V3 = {
  'ph_mixad': {},
  'ph_cen10': dict(region='cen', adapt=False),
  'ph_mixad05': dict(master_share=0.05, share_min=0.01),
  'ph_mixad20': dict(master_share=0.20),
  'b3_hgs': {},
}
V4 = {
  's_a005': dict(a0=0.05, a1=0.0005), 's_a02': dict(a0=0.2, a1=0.002), 's_a1': dict(a0=1.0, a1=0.01), 's_a02lo': dict(a0=0.2, a1=0.0002),
}
V5 = {
  's_a3': dict(a0=3.0, a1=0.03), 's_a10': dict(a0=10.0, a1=0.1), 's_a1lo': dict(a0=1.0, a1=0.001), 's_a3lo': dict(a0=3.0, a1=0.003),
  'p7_sa1': dict(harvest='acc', region='mix', adapt=True, master_share=0.05, share_min=0.01, accept='sa', a0=1.0, a1=0.01),
  'p7_sa3': dict(harvest='acc', region='mix', adapt=True, master_share=0.05, share_min=0.01, accept='sa', a0=3.0, a1=0.03),
}
SA3 = dict(accept='sa', a0=3.0, a1=0.03, harvest='acc', region='mix', adapt=True, share_min=0.01)
V6 = {
  'p8_late70': dict(SA3, first_master=0.7, harvest_start=0.6, master_share=0.05),
  'p8_late50': dict(SA3, first_master=0.5, harvest_start=0.4, master_share=0.05),
  'p8_end85': dict(SA3, first_master=0.85, harvest_start=0.75, master_share=0.20, adapt=False),
  'p8_late70_nb': dict(SA3, first_master=0.7, harvest_start=0.6, master_share=0.05, inject='best'),
  's2_a3': dict(a0=3.0, a1=0.03),
}
V7 = {
  'q_late70_nb': dict(SA3, first_master=0.7, harvest_start=0.6, master_share=0.05, inject='best'),
  'q_late70': dict(SA3, first_master=0.7, harvest_start=0.6, master_share=0.05),
  'q_rr4': dict(SA3, first_master=0.7, harvest_start=0.6, master_share=0.05, inject='best', region_min_routes=4, region_max=200),
  'q_rr4_s10': dict(SA3, first_master=0.6, harvest_start=0.5, master_share=0.10, inject='best', region_min_routes=4, region_max=200),
  'q_sa3': dict(a0=3.0, a1=0.03),
}
V0 = {
  'p_v5': {},
  'p_mix': dict(region='mix'),
  'p_adapt': dict(adapt=True),
  'p_mixad': dict(region='mix', adapt=True),
  'p_r80': dict(region_max=80),
  'p_r180': dict(region_max=180),
  'p_s05': dict(master_share=0.05),
  'p_s20': dict(master_share=0.20),
  'p_cust': dict(region='cust'),
  'p_mixad_end': dict(region='mix', adapt=True, end_frac=0.2, end_mult=2.0),
  'c_ws50': dict(ws=0.5), 'c_ws70': dict(ws=0.7), 'c_ws90': dict(ws=0.9), 'c_ws70lns': dict(ws=0.7, lns_only=True),
  'o_pci': dict(first='PARALLEL_CHEAPEST_INSERTION'), 'o_pca': dict(first='PATH_CHEAPEST_ARC'),
  'b_pyvrp': {}, 'b_hgs': {},
}
import sys
V = {'2': V2, '3': V3, '4': V4, '5': V5, '6': V6, '7': V7}[sys.argv[1]] if len(sys.argv) > 1 else V0
M = dict(p='path', c='cpsat', o='ortools', b=None, s='sa')
os.makedirs(ROOT + '/cfg', exist_ok=True)
jobs = []
SETS = ['gh1000', 'gh800', 'gh600'] if len(sys.argv) > 1 and sys.argv[1] in ('6', '7') else ['gh1000', 'gh800', 'gh600', 'gh400', 'gh200', 'sol']
for budget in ['long', 'short']:
    for st in SETS:
        for cls in ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']:
            for seed in range(2 if len(sys.argv) > 1 and sys.argv[1] in ('4', '5') else 3):
                for v, cfg in V.items():
                    meth = 'sa' if v == 'q_sa3' else 'pyvrp' if v.endswith('pyvrp') else ('hgs' if v.endswith('hgs') else ('pathh' if v.startswith('ph_') else ('path' if v.startswith('q_') else (M[v[0]] or v[2:]))))
                    cf = f'{ROOT}/cfg/dev_{v}.json'; json.dump({meth: cfg}, open(cf, 'w'))
                    jobs.append([meth, st, cls, seed, budget, 'dev', cf, f'{ROOT}/runs_dev/{v}'])
json.dump(jobs, open(ROOT + '/cfg/jobs_dev' + (sys.argv[1] if len(sys.argv) > 1 else '') + '.json', 'w'))
print(len(jobs))
