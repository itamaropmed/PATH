"""GNN baseline inference (venv_gnn, CPU, 1 thread). POMO attention-model policy trained by RL on synthetic Solomon-like
instances. Greedy decoding with the 8 dihedral augmentations, then sampling rounds until the time limit; best route set
with <= K routes is returned (best overall if none respects K). Prints one JSON line.
usage: gnn_worker.py <vrp> <T> <seed> <ckpt>"""
import sys, json, time, math, numpy as np, torch, vrplib
t0 = time.perf_counter(); el = lambda: time.perf_counter() - t0
torch.set_num_threads(1)
from tensordict import TensorDict
from rl4co.envs import CVRPTWEnv
from rl4co.models import POMO
from rl4co.data.transforms import StateAugmentation
from rl4co.envs.routing.cvrptw.generator import CVRPTWGenerator


class SolomonLike(CVRPTWGenerator):   # training generator; only needed to unpickle the checkpoint's hyperparameters
    pass


path, T, seed, ckpt = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
torch.manual_seed(seed)
I = vrplib.read_instance(path)
xy = np.asarray(I['node_coord'], float); q = np.asarray(I['demand'], float); tw = np.asarray(I['time_window'], float)
s = np.asarray(I['service_time'], float); Q = float(I['capacity']); K = int(I.get('vehicles', len(xy)))
n = len(xy) - 1
s = np.broadcast_to(s, (n + 1,)).astype(float).copy(); s[0] = 0.0
sc = max(xy[:, 0].max() - xy[:, 0].min(), xy[:, 1].max() - xy[:, 1].min())
lo = xy.min(0)
loc = (xy - lo) / sc
d0 = np.linalg.norm(loc - loc[0], axis=1)
H = (tw[0, 1] - tw[0, 0]) / sc
e = (tw[:, 0] - tw[0, 0]) / sc; l = (tw[:, 1] - tw[0, 0]) / sc; dur = s / sc
l[1:] = np.minimum(l[1:], H - d0[1:] - dur[1:] - 1e-4)          # true depot-return constraint, round-off margin
e[1:] = np.minimum(e[1:], l[1:]).clip(min=0)
td = TensorDict(dict(locs=torch.tensor(loc[1:], dtype=torch.float32)[None], depot=torch.tensor(loc[0], dtype=torch.float32)[None],
                     demand=torch.tensor(q[1:] / Q, dtype=torch.float32)[None], capacity=torch.ones(1, 1),
                     durations=torch.tensor(dur, dtype=torch.float32)[None],
                     time_windows=torch.tensor(np.stack([np.r_[0.0, e[1:]], np.r_[H, l[1:]]], -1), dtype=torch.float32)[None]),
                batch_size=[1])
env = CVRPTWEnv(check_solution=False)
model = POMO(env)
sd = torch.load(ckpt, map_location='cpu', weights_only=False)['state_dict']
model.load_state_dict(sd, strict=False); pol = model.policy.eval()
Dx = np.linalg.norm(xy[:, None] - xy[None], axis=-1)


def routes_of(a):
    R, cur = [], []
    for v in a:
        v = int(v)
        if v == 0:
            if cur: R.append(cur); cur = []
        else: cur.append(v)
    if cur: R.append(cur)
    return R


def cost(R):
    c = 0.0
    for r in R:
        p = 0
        for i in r: c += Dx[p, i]; p = i
        c += Dx[p, 0]
    return c


best = None; trace = []; rounds = 0
aug = StateAugmentation(num_augment=8)


def consider(actions):
    global best
    for a in actions:
        R = routes_of(a.tolist())
        if sorted(i for r in R for i in r) != list(range(1, n + 1)): continue
        key = (len(R) > K, cost(R))
        if best is None or key < best[0]:
            best = (key, R)
            if not key[0]: trace.append((round(el(), 3), int(round(key[1] * 10))))


with torch.inference_mode():
    tdr = aug(env.reset(td.clone()))
    out = pol(tdr, env, phase='test', decode_type='greedy', return_actions=True)
    consider(out['actions']); rounds += 1
    m = 4
    while el() < T:
        ts = el()
        tdr = aug(env.reset(td.clone())).repeat(m)
        out = pol(tdr, env, phase='test', decode_type='sampling', return_actions=True)
        consider(out['actions']); rounds += 1
        dt = el() - ts
        if dt < 0.25 * (T - el()) and m < 64: m *= 2
print(json.dumps(dict(routes=best[1] if best else None, time=el(), trace=trace,
                      info=dict(rounds=rounds, fleet_ok=(best is not None and not best[0][0]), scale=sc))))
