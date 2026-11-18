"""Load-gated job queue. python vrp_queue.py <jobs.json> <max_jobs> <reserve_idle_cores> <tag>
jobs.json: list of [method, set, cls, seed, budget, split, cfg, outroot]. Touch logs/STOP_<tag> to stop new launches."""
import sys, os, json, time, subprocess
ROOT = os.path.expanduser('~/PATH_Benchmarks/vrptw')
jobs = json.load(open(sys.argv[1])); MAXJ = int(sys.argv[2]); RES = int(sys.argv[3]); TAG = sys.argv[4]
LOG = os.path.join(ROOT, 'logs', f'queue_{TAG}.log'); JL = os.path.join(ROOT, 'logs', TAG); os.makedirs(JL, exist_ok=True)
PY = os.path.join(ROOT, 'venv/bin/python'); RUN = os.path.join(ROOT, 'code/vrp_run.py')


def log(m):
    with open(LOG, 'a') as f: f.write(time.strftime('%H:%M:%S ') + m + '\n')


def cpu():
    v = list(map(int, open('/proc/stat').readline().split()[1:])); return v[3] + v[4], sum(v)


def idle_cores():
    a = cpu(); time.sleep(2); b = cpu()
    return os.cpu_count() * (b[0] - a[0]) / max(1, b[1] - a[1])


OTHER_MAX = float(os.environ.get('OTHER_MAX', '1e9'))


def other_cores():
    """cores used by other users' processes (ps %cpu summed / 100)"""
    me = os.getuid(); tot = 0.0
    out = subprocess.run(['ps', '-eo', 'uid=,pcpu='], capture_output=True, text=True).stdout
    for line in out.splitlines():
        u, c = line.split()
        if int(u) != me: tot += float(c)
    return tot / 100


def done_file(j):
    m, st, cls, seed, budget, split = j[:6]; root = j[7] if len(j) > 7 and j[7] else os.path.join(ROOT, 'runs')
    return os.path.join(root, budget, st, f'{m}_{cls}_s{seed}_{split}.done')


env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')
todo = [j for j in jobs if not os.path.exists(done_file(j))]
log(f'start {len(todo)}/{len(jobs)} jobs max={MAXJ} reserve={RES}')
run = []; ndone = 0
while todo or run:
    for p, j in list(run):
        if p.poll() is not None:
            run.remove((p, j)); ndone += 1
            log(f'done ({ndone}) rc={p.returncode} {" ".join(map(str, j[:6]))}' + ('' if os.path.exists(done_file(j)) else ' PROBLEM'))
    if todo and not os.path.exists(os.path.join(ROOT, 'logs', 'STOP_' + TAG)) and len(run) < MAXJ:
        idle = idle_cores(); oth = other_cores()
        k = int(min(MAXJ - len(run), max(0, idle - RES), 16)) if oth <= OTHER_MAX else 0
        if k == 0 and oth > OTHER_MAX: log(f'waiting: other users use {oth:.0f} cores'); time.sleep(280)
        for _ in range(k):
            if not todo: break
            j = todo.pop(0)
            args = [PY, RUN] + [str(x) for x in j[:6]] + [j[6] if len(j) > 6 and j[6] else '-'] + ([j[7]] if len(j) > 7 and j[7] else [])
            lf = open(os.path.join(JL, '_'.join(map(str, j[:6])) + '.log'), 'w')
            run.append((subprocess.Popen(args, stdout=lf, stderr=subprocess.STDOUT, cwd=os.path.join(ROOT, 'code'), env=env, start_new_session=True), j))
        log(f'running {len(run)} todo {len(todo)} idle {idle:.0f}')
    time.sleep(20)
log('all jobs complete')
