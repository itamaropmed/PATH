import json, itertools
from pathlib import Path
import sys
B = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('.')
N = int(sys.argv[2]) if len(sys.argv) > 2 else 5
TIMES = [60, 120, 300, 600, 900, 1800]
F = {'unfilled_p3': 2, 'missing_p3': 5, 'weekly': 7}

def prod_curve(s):
    pts = [json.loads(l) for l in open(B / f'prod1800-s{s}/progress.jsonl')]
    return [(p['t'], p['obj']) for p in pts]  # solver time only: model build is not charged

def path_curve(s):
    c = json.load(open(B / f'path-s{s}.clock.json'))
    off = c['start_wall_s'] + c['export_s']
    pts = [json.loads(l) for l in open(B / f'path-s{s}/progress.jsonl')]
    return [(p['t'] + off, p['head']) for p in pts]

def at(curve, T):
    best = None
    for t, v in curve:
        if t <= T:
            best = v
    return best

def wilcoxon_exact(d):
    d = [x for x in d if x != 0]
    n = len(d)
    if n == 0:
        return 1.0, 1.0
    ranks = sorted(range(n), key=lambda i: abs(d[i]))
    r = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(d[ranks[j + 1]]) == abs(d[ranks[i]]):
            j += 1
        for k in range(i, j + 1):
            r[ranks[k]] = (i + j) / 2 + 1
        i = j + 1
    w = sum(r[i] for i in range(n) if d[i] > 0)
    dist = [sum(r[i] for i in range(n) if signs[i]) for signs in itertools.product([0, 1], repeat=n)]
    ge = sum(x >= w for x in dist) / len(dist)
    le = sum(x <= w for x in dist) / len(dist)
    return ge, min(1.0, 2 * min(ge, le))

out = {}
P = {s: prod_curve(s) for s in range(N)}
Q = {s: path_curve(s) for s in range(N)}
for T in TIMES:
    row = {}
    for name, k in F.items():
        pv = [at(P[s], T) for s in range(N)]
        qv = [at(Q[s], T) for s in range(N)]
        pv = [None if v is None else v[k] for v in pv]
        qv = [None if v is None else v[k] for v in qv]
        row[name] = {'prod': pv, 'path': qv}
        if None not in pv and None not in qv:
            d = [p - q for p, q in zip(pv, qv)]  # >0: PATH better
            w = sum(x > 0 for x in d); t_ = sum(x == 0 for x in d); l = sum(x < 0 for x in d)
            one, two = wilcoxon_exact(d)
            row[name].update({'path_W_T_L': [w, t_, l], 'p_one_sided_path_better': round(one, 4),
                              'p_two_sided': round(two, 4)})
    out[T] = row
lex = []
for s in range(N):
    p = at(P[s], 1800)[:8]; q = at(Q[s], 1800)[:8]
    lex.append('PATH' if q < p else ('prod' if p < q else 'tie'))
out['lexicographic_winner_at_30min'] = lex
out['path_start_offsets'] = {s: json.load(open(B / f'path-s{s}.clock.json')) for s in range(N)}
out['path_first_record_s'] = {s: Q[s][0][0] for s in range(N)}
json.dump(out, open(B / 'analysis.json', 'w'), indent=1)
for T in TIMES:
    print('T', T // 60, 'min')
    for name in F:
        r = out[T][name]
        print('  ', name, 'prod', r['prod'], 'path', r['path'], r.get('path_W_T_L'), r.get('p_one_sided_path_better'), r.get('p_two_sided'))
print('lex winner', lex)
print('first PATH record (s):', out['path_first_record_s'])
