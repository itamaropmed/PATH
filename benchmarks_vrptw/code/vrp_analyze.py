"""python vrp_analyze.py dev            -> dev-grid table (runs_dev/<variant>)
   python vrp_analyze.py full [split]   -> main tables from runs/ (default split=test), Wilcoxon PATH vs each method"""
import sys, os, json, glob, collections, numpy as np
from scipy.stats import wilcoxon
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw')
SETS = ['sol', 'gh200', 'gh400', 'gh600', 'gh800', 'gh1000']; CLS = ['C1', 'C2', 'R1', 'R2', 'RC1', 'RC2']


def read(root, label=None, split=None):
    R = []
    for f in glob.glob(f'{root}/*/*/*.jsonl'):
        for line in open(f):
            try: j = json.loads(line)
            except Exception: continue
            if split and j['split'] != split: continue
            if label: j['method'] = label
            R.append(j)
    return R


def table(R, methods, budgets, rowkey='set', fmt='%.3f'):
    # per instance seed-mean gap; infeasible/no solution counted separately
    g = collections.defaultdict(list); bad = collections.Counter()
    for j in R:
        if j['gap'] is None: bad[(j['method'], j['T_budget'], j[rowkey])] += 1; continue
        g[(j['method'], j['T_budget'], j[rowkey], j['inst'])].append(j['gap'])
    out = []
    for b in budgets:
        out.append(f'\n### budget {b}\n| {rowkey} | ' + ' | '.join(methods) + ' |\n|' + '---|' * (len(methods) + 1))
        keys = sorted({k[2] for k in g if k[1] == b}, key=lambda x: (SETS + CLS + [x]).index(x) if x in SETS + CLS else 99)
        for rk in keys + ['ALL']:
            cells = []
            for m in methods:
                v = [np.mean(x) for k, x in g.items() if k[0] == m and k[1] == b and (rk == 'ALL' or k[2] == rk)]
                nb = sum(c for k, c in bad.items() if k[0] == m and k[1] == b and (rk == 'ALL' or k[2] == rk))
                cells.append((fmt % np.mean(v) if v else '–') + (f' ({len(v)}' + (f', {nb} bad' if nb else '') + ')'))
            out.append(f'| {rk} | ' + ' | '.join(cells) + ' |')
    return '\n'.join(out), g


def budget_of(j):
    return 'short' if abs(j['T'] - 0.06 * j['n']) < 1e-6 else ('long' if abs(j['T'] - 0.3 * j['n']) < 1e-6 else str(j['T']))


def wil(g, a, b, budget, rk=None, rowkey='set'):
    A = {k[3]: np.mean(v) for k, v in g.items() if k[0] == a and k[1] == budget and (rk is None or k[2] == rk)}
    B = {k[3]: np.mean(v) for k, v in g.items() if k[0] == b and k[1] == budget and (rk is None or k[2] == rk)}
    ks = sorted(set(A) & set(B)); d = np.array([A[k] - B[k] for k in ks])
    w, l_, t = int((d < -1e-9).sum()), int((d > 1e-9).sum()), int((abs(d) <= 1e-9).sum())
    p = wilcoxon(d[abs(d) > 1e-9]).pvalue if w + l_ >= 6 else float('nan')
    return w, l_, t, p, (np.mean([A[k] for k in ks]) if ks else np.nan), (np.mean([B[k] for k in ks]) if ks else np.nan)


if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'dev':
        R = []
        vs = sorted(os.listdir(ROOT + '/runs_dev'))
        for v in vs: R += read(f'{ROOT}/runs_dev/{v}', label=v)
        for j in R: j['T_budget'] = budget_of(j)
        t, g = table(R, vs, ['short', 'long'])
        print(t)
        for b in ['short', 'long']:
            print(f'\n{b}: vs b_pyvrp / b_hgs (wins/losses/ties, p)')
            for v in vs:
                if v.startswith('p_'):
                    r1 = wil(g, v, 'b_pyvrp', b); r2 = wil(g, v, 'b_hgs', b)
                    print(f'  {v:12s} vs pyvrp {r1[0]}/{r1[1]}/{r1[2]} p={r1[3]:.3g}   vs hgs {r2[0]}/{r2[1]}/{r2[2]} p={r2[3]:.3g}')
    else:
        split = sys.argv[2] if len(sys.argv) > 2 else 'test'
        R = read(os.environ.get('VRP_RUNS', ROOT + '/runs'), split=split if split != 'all' else None)
        for j in R: j['T_budget'] = budget_of(j)
        ms = [m for m in ['path', 'hgs', 'pyvrp', 'sa', 'cpsat', 'ortools', 'gnn', 'i1'] if any(j['method'] == m for j in R)]
        nchk = collections.Counter((j['method'], j['check']) for j in R)
        print('runs per method/check:', dict(nchk))
        for rowkey in ['set', 'cls']:
            t, g = table(R, ms, ['short', 'long'], rowkey=rowkey); print(t)
        t, g = table(R, ms, ['short', 'long'], rowkey='set')
        for b in ['short', 'long']:
            print(f'\n### PATH vs each method, {b} (instances better/worse/tie, Wilcoxon p on per-instance seed means)')
            for m in ms[1:]:
                if m == 'i1': continue
                line = []
                for rk in SETS + [None]:
                    w, l_, tt, p, a, bb = wil(g, 'path', m, b, rk)
                    if w + l_ + tt: line.append(f'{rk or "ALL"} {w}/{l_}/{tt} p={p:.2g}')
                print(f'  vs {m}: ' + ' | '.join(line))
