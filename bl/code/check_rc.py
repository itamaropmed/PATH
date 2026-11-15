"""Compare my reduced-cost formula with GLOP's, and show the LP's binding rows."""

import pickle
import sys

import path.week_bound as wb
from path.core import load_instance
from path.week import make_column, patients, split_schedule

inst = wb.INST = load_instance(sys.argv[1])
incumbent = split_schedule(inst, wb.read_sessions(sys.argv[2]), 'incumbent')
cols = pickle.load(open(sys.argv[3], 'rb')) if len(sys.argv) > 3 else []
for locks in (True, False):
    m = wb.MasterLP(inst, incumbent, locks=locks)
    for p in patients(inst):
        m.add(make_column(inst, p, (), 'empty'))
    for c in incumbent.values():
        m.add(c)
    for c in cols:
        m.add(c)
    z, duals = m.solve()
    worst = max(abs(m.reduced_cost(duals, c) - x.reduced_cost()) for x, c in m.cols)
    print(f'locks={locks} cols {len(m.cols)} LP {-z - wb.group_constant(inst):.2f} max |rc mine - glop| {worst:.3g}')
    big = sorted(((abs(v), k, v) for k, v in duals.items() if abs(v) > 1e-6 and k[0] != 'conv'), reverse=True)[:12]
    for _, k, v in big:
        print('   dual', k, round(v, 3))
    frac = sum(1 for x, _ in m.cols if 1e-6 < x.solution_value() < 1 - 1e-6)
    print('   fractional columns', frac)
