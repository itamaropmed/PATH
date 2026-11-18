"""GNN baseline for VRPTW: POMO (attention-model GNN encoder + autoregressive decoder, RL4CO) trained by REINFORCE with
the POMO shared baseline on SYNTHETIC Solomon-like instances only (R / C / RC layouts, short and long horizons, varying
time-window density and width). No benchmark instance is used for training.
usage: train_gnn.py <n> <max_time hh:mm:ss> <out_dir> [epochs] [train_size]"""
import sys, os, torch
from tensordict import TensorDict
from rl4co.envs import CVRPTWEnv
from rl4co.envs.routing.cvrptw.generator import CVRPTWGenerator
from rl4co.models import POMO
from rl4co.utils.trainer import RL4COTrainer
from lightning.pytorch.callbacks import ModelCheckpoint


class SolomonLike(CVRPTWGenerator):
    """coordinates and times share one scale (Solomon units / 100): travel time = distance."""
    def _generate(self, batch_size):
        B = batch_size[0] if isinstance(batch_size, (list, tuple, torch.Size)) else batch_size
        n = self.num_loc
        kind = torch.randint(0, 3, (B,))            # 0 R, 1 C, 2 RC
        typ = torch.randint(0, 2, (B,))             # 0 short horizon, 1 long horizon
        R = torch.rand(B, n, 2)
        k = 10; cen = 0.1 + 0.8 * torch.rand(B, k, 2)
        lab = torch.randint(0, k, (B, n))
        Cpts = (torch.gather(cen, 1, lab[..., None].expand(B, n, 2)) + 0.04 * torch.randn(B, n, 2)).clamp(0, 1)
        half = (torch.arange(n) < n // 2)[None, :, None]
        locs = torch.where((kind == 0)[:, None, None], R, torch.where((kind == 1)[:, None, None], Cpts, torch.where(half, Cpts, R)))
        depot = 0.3 + 0.4 * torch.rand(B, 2)
        isC = (kind == 1)
        s = torch.where(isC, torch.full((B,), 0.9), torch.full((B,), 0.1))
        H = torch.where(typ == 0, torch.where(isC, torch.full((B,), 12.4), torch.full((B,), 2.3)),
                        torch.where(isC, torch.full((B,), 33.9), torch.full((B,), 10.0)))
        H = H * (0.85 + 0.3 * torch.rand(B))
        cap = torch.where(typ == 0, torch.full((B,), 200.), torch.where(isC, torch.full((B,), 700.), torch.full((B,), 1000.)))
        dem = torch.randint(1, 51, (B, n)).float()
        d0 = (locs - depot[:, None, :]).norm(dim=-1)
        H = torch.maximum(H, 2 * d0.max(1).values + s + 0.1)       # every customer can be served on its own route
        latest = (H[:, None] - d0 - s[:, None] - 0.01).clamp(min=0.05)   # margin: float round-off at the depot deadline
        dens = torch.tensor([0.25, 0.5, 0.75, 1.0])[torch.randint(0, 4, (B,))]
        has = torch.rand(B, n) < dens[:, None]
        width = H[:, None] * (0.03 + 0.25 * torch.rand(B, n))
        c = d0 + (latest - d0).clamp(min=0) * torch.rand(B, n)
        e = torch.where(has, (c - width / 2).clamp(min=0), torch.zeros(B, n))
        l = torch.where(has, torch.minimum(c + width / 2, latest), latest)
        l = torch.maximum(l, torch.minimum(d0, latest))       # every customer reachable directly from the depot
        e = torch.minimum(e, l - 1e-3).clamp(min=0)
        tw = torch.cat([torch.stack([torch.zeros(B), H], -1)[:, None, :], torch.stack([e, l], -1)], 1)
        dur = torch.cat([torch.zeros(B, 1), s[:, None].expand(B, n)], 1)
        return TensorDict(dict(locs=locs, depot=depot, demand=dem / cap[:, None], capacity=torch.ones(B, 1),
                               durations=dur, time_windows=tw), batch_size=[B])


if __name__ == '__main__':
    n, tmax, out = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    epochs = int(sys.argv[4]) if len(sys.argv) > 4 else 1000
    tsize = int(sys.argv[5]) if len(sys.argv) > 5 else 100_000
    os.makedirs(out, exist_ok=True)
    env = CVRPTWEnv(generator=SolomonLike(num_loc=n), check_solution=False)
    model = POMO(env, batch_size=64, train_data_size=tsize, val_data_size=512, optimizer_kwargs=dict(lr=1e-4, weight_decay=1e-6))
    ck = ModelCheckpoint(dirpath=out, filename='best', monitor='val/reward', mode='max', save_last=True)
    tr = RL4COTrainer(max_epochs=epochs, max_time=tmax, accelerator='gpu', devices=1, callbacks=[ck], logger=None,
                      default_root_dir=out, gradient_clip_val=1.0)
    tr.fit(model)
    torch.save(model.policy.state_dict(), os.path.join(out, 'policy_last.pt'))
    print('done', ck.best_model_path, ck.best_model_score)
