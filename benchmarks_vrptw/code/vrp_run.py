"""python vrp_run.py <method> <set> <cls> <seed> <budget> <split> [cfg.json] [outroot]
set: sol gh200 gh400 gh600 gh800 gh1000 | cls: C1 C2 R1 R2 RC1 RC2 | budget: short (0.06 s/customer) long (0.3 s/customer) or a number
split: dev (every 10th instance of each set, sorted) | test | all. Resumable per instance."""
import sys, os, json, glob, subprocess, time
os.environ.setdefault('OMP_NUM_THREADS', '1')
import vrplib
import vrp_methods as M

ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw')
SETDIR = dict(sol='Solomon', gh200='GH200', gh400='GH400', gh600='GH600', gh800='GH800', gh1000='')
BUDGET = dict(short=0.06, long=0.3)


def instances(st, split='all'):
    d = os.path.join(ROOT, 'inst/VRPTW', SETDIR[st])
    fs = sorted(glob.glob(d + ('/*.vrp' if st != 'gh1000' else '/*_10_*.vrp')))
    out = []
    for k, f in enumerate(fs):
        name = os.path.basename(f)[:-4]
        cls = name.split('_')[0] if '_' in name else name[:-2]
        sp = 'dev' if k % 10 == 0 else 'test'
        if split in ('all', sp): out.append((f, name, cls, sp))
    return out


def engine(n, budget):
    """PATH route-generator engine, rule fixed on the dev split: HGS for n <= 400, and for n <= 600 at the long budget;
    ILS otherwise (HGS cannot converge on large instances in the time given)."""
    return 'hgs' if n <= 400 else 'ils'   # v7 (dev rounds 6-7): n >= 600 uses the SA-engine PATH (cfg path.ils)


def main():
    method, st, cls, seed, budget, split = sys.argv[1:7]
    seed = int(seed); cfg = {}
    if len(sys.argv) > 7 and sys.argv[7] not in ('', '-'):
        cfg = json.load(open(sys.argv[7])).get(method, {})
    outroot = sys.argv[8] if len(sys.argv) > 8 else os.path.join(ROOT, 'runs')
    od = os.path.join(outroot, budget, st); os.makedirs(od, exist_ok=True)
    outf = os.path.join(od, f'{method}_{cls}_s{seed}.jsonl')
    done = set()
    if os.path.exists(outf):
        for line in open(outf):
            try: done.add(json.loads(line)['inst'])
            except Exception: pass
    fac = BUDGET.get(budget)
    for f, name, c, sp in instances(st, split):
        if c != cls or name in done: continue
        P = M.load(f); n = P['n']
        T = fac * n if fac else float(budget)
        bks = round(vrplib.read_solution(f[:-4] + '.sol')['cost'] * 10)
        if method == 'hgs':
            out = subprocess.run([os.path.join(ROOT, 'venv_hgs/bin/python'), os.path.join(ROOT, 'code/hgs_worker.py'), f, str(T), str(seed)],
                                 capture_output=True, text=True)
            j = json.loads(out.stdout.strip().splitlines()[-1])
            routes, t, info, tr = j['routes'], j['time'], dict(iters=j['iters']), j['trace']
        elif method == 'pathh' or (method == 'path' and 'ils' in cfg and engine(n, budget) == 'hgs'):
            hc = (cfg.get('hgs_long', cfg.get('hgs', {})) if budget == 'long' else cfg.get('hgs', {})) if method == 'path' else cfg   # dev round 9: long budget starts masters at 50%
            out = subprocess.run([os.path.join(ROOT, 'venv_hgs/bin/python'), os.path.join(ROOT, 'code/path_hgs_worker.py'), f, str(T), str(seed), json.dumps(hc)],
                                 capture_output=True, text=True)
            j = json.loads(out.stdout.strip().splitlines()[-1])
            routes, t, info, tr = j['routes'], j['time'], j['info'], j['trace']; info['engine'] = 'hgs'
        elif method == 'gnn':
            ck = os.path.join(ROOT, 'gnn_models', 'gnn_n100.ckpt' if n <= 100 else 'gnn_n200.ckpt')
            out = subprocess.run([os.path.join(ROOT, 'venv_gnn/bin/python'), os.path.join(ROOT, 'code/gnn_worker.py'), f, str(T), str(seed), ck],
                                 capture_output=True, text=True, env=dict(os.environ, OMP_NUM_THREADS='1'))
            j = json.loads(out.stdout.strip().splitlines()[-1])
            routes, t, info, tr = j['routes'], j['time'], j['info'], j['trace']
        elif method == 'path' and 'ils' in cfg:
            routes, t, info, tr = M.run_path(P, T, seed=seed, cfg=cfg['ils']); info['engine'] = 'sa' if cfg['ils'].get('accept') == 'sa' else 'ils'
        else:
            routes, t, info, tr = M.METHODS[method](P, T, seed=seed, cfg=cfg)
        cost = M.sol_cost(P, routes) if routes else None
        chk = M.check(P, routes) if routes else 'nosol'
        rec = dict(inst=name, set=st, cls=c, split=sp, n=n, T=T, seed=seed, method=method, cost=cost, bks=bks,
                   gap=(100.0 * (cost - bks) / bks if cost is not None and chk is None else None),
                   nroutes=len([r for r in routes if r]) if routes else None, time=round(t, 2), check=chk,
                   info=info, trace=tr, ts=round(time.time()), load1=round(os.getloadavg()[0], 1))
        with open(outf, 'a') as fo: fo.write(json.dumps(rec, default=float) + '\n')
    open(outf[:-6] + f'_{split}.done', 'w').write(time.ctime())


if __name__ == '__main__':
    main()
