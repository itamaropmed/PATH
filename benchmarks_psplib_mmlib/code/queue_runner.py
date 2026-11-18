"""PATH_Benchmarks queue: runs every (set, method, seed) job with 15 worker processes each.
A new job starts only when the machine has >= 15 + RESERVE idle cores (measured from the number of
measured CPU idle time in /proc/stat, median of 3 x 3 s), so other users' runs are never starved.
Jobs are resumable: a job's jsonl is appended per instance; finished jobs get a .done marker.
usage: nohup python queue_runner.py &      (stop: touch ~/PATH_Benchmarks/STOP)
"""
import os, sys, time, json, subprocess, statistics

ROOT = os.path.expanduser("~/PATH_Benchmarks")
PY = f"{ROOT}/.venv/bin/python"
NCPU = os.cpu_count()
PER_JOB = int(os.environ.get("PER_JOB", 15))
RESERVE = int(os.environ.get("RESERVE", 4))
SETTLE = int(os.environ.get("SETTLE", 20))
MAX_JOBS = int(os.environ.get("MAX_JOBS", 16))
SETS = os.environ.get("PB_SETS", "j30,mmlib50,j60,mmlib100,j90,j120,mmlibplus").split(",")
NINST = dict(j30=480, j60=480, j90=480, j120=600, mmlib50=540, mmlib100=540, mmlibplus=3240)
QLOG = os.environ.get("PB_QLOG", "queue")
METHODS = os.environ.get("PB_METHODS", "path,hartmann,cpsat,sa,gnn,human").split(",")
PROTOS = {"s": "1000,5000,50000", "t": os.environ.get("PB_TIMES", "t1,t5")}
SEEDS = range(int(os.environ.get("PB_NSEEDS", 5)))


def log(msg):
    with open(f"{ROOT}/logs/{QLOG}.log", "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def _cpu():
    a = open("/proc/stat").readline().split()[1:]
    a = list(map(int, a))
    return sum(a[:8]), a[3] + a[4]


def idle_cores():
    """Idle cores from /proc/stat (idle + iowait share over 3 x 3 s, median)."""
    xs = []
    for _ in range(3):
        t1, i1 = _cpu(); time.sleep(3); t2, i2 = _cpu()
        xs.append(NCPU * (i2 - i1) / max(1, t2 - t1))
    return statistics.median(xs)


def paths(s, m, sd, pr="s"):
    tag = "" if pr == "s" else "_time"
    base = f"{ROOT}/runs/{s}/{m}{tag}_s{sd}"
    return base + ".jsonl", base + ".done", f"{ROOT}/logs/{s}_{m}{tag}_s{sd}.log"


def complete(s, m, sd, pr="s"):
    out, done, _ = paths(s, m, sd, pr)
    if not os.path.exists(out):
        return False
    names = set()
    for l in open(out):
        j = json.loads(l)
        if "error" not in j:
            names.add(j["name"])
    return len(names) >= NINST[s]


class Adopted:
    """A run_bench job left running by a previous queue process."""
    def __init__(self, pid):
        self.pid, self.returncode = pid, None

    def poll(self):
        if os.path.exists(f"/proc/{self.pid}"):
            return None
        self.returncode = 0
        return 0

    def wait(self):
        while self.poll() is None:
            time.sleep(5)


def adopt_running():
    out = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            a = open(f"/proc/{d}/cmdline", "rb").read().split(b"\0")
        except OSError:
            continue
        a = [x.decode() for x in a if x]
        if len(a) >= 5 and a[1].endswith("run_bench.py") and os.getppid() != int(d):
            try:
                ppid = int(open(f"/proc/{d}/stat").read().split(")")[1].split()[1])
            except Exception:
                continue
            k = (a[2], a[3], int(a[4]), "t" if len(a) > 6 and a[6].startswith("t") else "s")
            par = open(f"/proc/{ppid}/cmdline", "rb").read() if os.path.exists(f"/proc/{ppid}") else b""
            if b"run_bench.py" not in par:        # the job's main process, not a pool worker
                out[k] = Adopted(int(d))
    return out


def main():
    os.makedirs(f"{ROOT}/logs", exist_ok=True)
    TSETS = os.environ.get("PB_TSETS", ",".join(SETS)).split(",")
    PR = os.environ.get("PB_PROTOS", "s,t").split(",")
    queue = [(s, m, sd, pr) for pr in PR for s in (TSETS if pr == "t" else SETS) for sd in SEEDS for m in METHODS
             if not (m == "human" and (sd > 0 or pr == "t"))]
    running = {} if os.environ.get("PB_NOADOPT") else adopt_running()
    tries = {}
    if running:
        log(f"adopted running jobs: {list(running)}")
    log(f"queue start: {len(queue)} jobs, {PER_JOB} procs each, reserve {RESERVE}, max {MAX_JOBS}")
    while True:
        if os.path.exists(f"{ROOT}/STOP"):
            log("STOP file found: not launching new jobs; waiting for running ones")
            for p in running.values():
                p.wait()
            break
        for k, p in list(running.items()):
            if p.poll() is not None:
                out, done, lg = paths(*k)
                if p.returncode == 0 and complete(*k):
                    open(done, "w").write(time.strftime("%Y-%m-%d %H:%M:%S\n")); log(f"done {k}")
                else:
                    tries[k] = tries.get(k, 0) + 1
                    if tries[k] < 3:
                        log(f"finished with problems {k} rc={p.returncode}; retry {tries[k]} (missing instances only)")
                        queue.append(k)
                    else:
                        log(f"GAVE UP {k} after 3 attempts; see its log")
                del running[k]
        pending = [k for k in queue if k not in running and not os.path.exists(paths(*k)[1])]
        queue = pending
        if not queue and not running:
            log("all jobs complete"); break
        if queue and len(running) < MAX_JOBS:
            free = idle_cores()
            if free >= PER_JOB + RESERVE:
                k = queue.pop(0)
                s, m, sd, pr = k
                out, done, lg = paths(*k)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                env = dict(os.environ, NPROC=str(PER_JOB), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
                p = subprocess.Popen([PY, "run_bench.py", s, m, str(sd), out, PROTOS[pr]], cwd=f"{ROOT}/code",
                                     stdout=open(lg, "a"), stderr=subprocess.STDOUT, env=env)
                running[k] = p
                log(f"launch {k} pid={p.pid} idle_cores={free:.0f} running_jobs={len(running)}")
                with open(f"{ROOT}/logs/{QLOG}_state.json", "w") as f:
                    json.dump(dict(running=[list(x) for x in running], queued=len(queue)), f)
                time.sleep(SETTLE)      # let the load settle before measuring again
                continue
        with open(f"{ROOT}/logs/{QLOG}_state.json", "w") as f:
            json.dump(dict(running=[list(x) for x in running], queued=len(queue)), f)
        time.sleep(20)


if __name__ == "__main__":
    main()
