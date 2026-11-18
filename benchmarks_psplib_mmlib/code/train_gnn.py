"""Train the GNN priority policy (same architecture / recipe as before: 3-layer message passing over the
precedence graph, Plackett-Luce sampling of activity lists, PPO with a shared per-instance baseline).
Leakage-free: trains ONLY on the development split (every 20th instance of each set), the same split
used for all tuning; the reported test split is never seen.
  sm : from scratch on the single-mode dev instances (J30/J60/J90/J120)      -> gnn_policy.npz
  mm : fine-tune the sm policy on the multi-mode dev instances (MMLIB*)       -> gnn_policy_mm.npz
usage: python train_gnn.py sm|mm [minutes]
"""
import os
for _v in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import sys, time, json
import numpy as np
from numba import njit
import torch

from baselines import build_gnn, graph_tensors, pl_sample, GNNNumpy
from core import serial_sgs, makespan, seed_numba
from run_bench import files_of, parse_sm, SM_SETS, MM_SETS


@njit(cache=True)
def elig_masks(lst, pptr, pidx, sptr, sidx):
    n = lst.shape[0]
    npred = np.zeros(n, np.int32)
    for a in range(n):
        npred[a] = pptr[a + 1] - pptr[a]
    elig = np.zeros(n, np.bool_)
    for a in range(n):
        if npred[a] == 0:
            elig[a] = True
    M = np.zeros((n, n), np.bool_)
    for k in range(n):
        for a in range(n):
            M[k, a] = elig[a]
        p = lst[k]
        elig[p] = False
        for q in range(sptr[p], sptr[p + 1]):
            b = sidx[q]
            npred[b] -= 1
            if npred[b] == 0:
                elig[b] = True
    return M


def dev_items(kind):
    out = []
    sets = SM_SETS if kind == "sm" else MM_SETS
    for s in sets:
        fs = files_of(s)
        names = sorted(nm for _, nm in fs)
        dev = set(names[::20])
        for f, nm in fs:
            if nm not in dev:
                continue
            if kind == "sm":
                inst = parse_sm(f, nm)
                feat = inst
                dec = (lambda inst: (lambda l: int(makespan(serial_sgs(l, inst.dur, inst.req, inst.cap, inst.pptr, inst.pidx, inst.T), inst.dur))))(inst)
            else:
                from bench_data import parse_mm, reduce_modes
                from mm_core import MMCtx, gnn_feature_inst
                I, _ = reduce_modes(parse_mm(f, nm))
                if I is None:
                    continue
                try:
                    ctx = MMCtx(I)
                except AssertionError:
                    continue
                feat = gnn_feature_inst(I)
                dec = (lambda ctx: (lambda l: (lambda r: int(r[2]) if r[3] == 0 else int(1.5 * ctx.Tub))(ctx.decode_look(l))))(ctx)
            out.append((nm, feat, graph_tensors(feat), dec))
    return out


def save(model, path):
    np.savez(path, **{k: v.detach().double().numpy() for k, v in model.state_dict().items()})


def main():
    kind = sys.argv[1]
    minutes = float(sys.argv[2]) if len(sys.argv) > 2 else 40
    torch.set_num_threads(int(os.environ.get("TORCH_THREADS", 8)))
    torch.manual_seed(0); rng = np.random.default_rng(0); seed_numba(1)
    items = dev_items(kind)
    rng.shuffle(items)
    nval = max(8, len(items) // 6)
    val, tr = items[:nval], items[nval:]
    print(kind, "train", len(tr), "val", len(val), flush=True)
    model = build_gnn(items[0][2][0].shape[1])
    if kind == "mm":
        sd = {k: torch.tensor(v, dtype=torch.float32) for k, v in np.load("gnn_policy.npz").items()}
        model.load_state_dict(sd)
    opt = torch.optim.Adam(model.parameters(), lr=3e-4 if kind == "sm" else 1e-4)
    K, BI, EPOCHS, CLIP = 16, 8, 3, 0.2

    def val_score():
        tot = []
        with torch.no_grad():
            for nm, inst, (x, Ap, As), dec in val:
                sc = model(x, Ap, As).double().numpy()
                best = min(dec(pl_sample(sc, inst.pptr, inst.pidx, inst.sptr, inst.sidx, 1.0, k == 0)) for k in range(16))
                tot.append(best / max(1, inst.lb0))
        return float(np.mean(tot))

    best_v = val_score(); save(model, f"gnn_policy_{kind}_best.npz")
    print("init val", round(best_v, 4), flush=True)
    t0, it = time.time(), 0
    while time.time() - t0 < minutes * 60:
        it += 1
        batch = [tr[i] for i in rng.choice(len(tr), BI, replace=False)]
        data = []
        with torch.no_grad():
            for nm, inst, (x, Ap, As), dec in batch:
                sc = model(x, Ap, As).double().numpy()
                lists = [pl_sample(sc, inst.pptr, inst.pidx, inst.sptr, inst.sidx, 1.0, False) for _ in range(K)]
                ms = np.array([dec(l) for l in lists], float)
                adv = (ms.mean() - ms) / max(1e-9, ms.mean())
                if adv.std() > 1e-12:
                    adv = adv / adv.std()
                masks = [torch.tensor(elig_masks(l, inst.pptr, inst.pidx, inst.sptr, inst.sidx)) for l in lists]
                data.append((x, Ap, As, [torch.tensor(l.astype(np.int64)) for l in lists], masks, torch.tensor(adv, dtype=torch.float32)))

        def logps(x, Ap, As, lists, masks):
            s = model(x, Ap, As)
            out = []
            for l, M in zip(lists, masks):
                S = s.unsqueeze(0).expand(M.shape[0], -1).masked_fill(~M, -1e9)
                out.append((s[l] - torch.logsumexp(S, 1)).sum())
            return torch.stack(out)
        with torch.no_grad():
            old = [logps(x, Ap, As, L, Ms) for x, Ap, As, L, Ms, _ in data]
        for _ in range(EPOCHS):
            opt.zero_grad()
            loss = 0.0
            for (x, Ap, As, L, Ms, A), lo in zip(data, old):
                lp = logps(x, Ap, As, L, Ms)
                r = torch.exp(torch.clamp(lp - lo, -20, 20))
                loss = loss - torch.min(r * A, torch.clamp(r, 1 - CLIP, 1 + CLIP) * A).mean() / len(data)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
        if it % 25 == 0:
            v = val_score()
            if v < best_v:
                best_v = v; save(model, f"gnn_policy_{kind}_best.npz")
            print(f"it {it} {time.time() - t0:.0f}s val {v:.4f} best {best_v:.4f}", flush=True)
    final = "gnn_policy.npz" if kind == "sm" else "gnn_policy_mm.npz"
    os.replace(f"gnn_policy_{kind}_best.npz", final)
    print("saved", final, "val", best_v, flush=True)


if __name__ == "__main__":
    main()
