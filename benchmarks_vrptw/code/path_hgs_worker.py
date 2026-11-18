"""PATH with the HGS route generator (PyVRP 0.11.3 genetic algorithm, run in venv_hgs).
Pathway = feasible route; conflict hyperlink per customer (exactly once) + fleet hyperlink (<= K).
Every feasible offspring's routes go to the route bank; periodically a LOCAL hypergraph master (CP-SAT exact set
partition over the banked routes inside a region of the incumbent) recombines pathways; the result is polished by the
HGS local search and inserted into the population. Prints one JSON line.
usage: path_hgs_worker.py <vrp> <T> <seed> <cfg-json>"""
import sys, json, time, numpy as np, pyvrp
from pyvrp import GeneticAlgorithm, Population, PenaltyManager, RandomNumberGenerator, Solution
from pyvrp.crossover import selective_route_exchange as srex
from pyvrp.search import LocalSearch, compute_neighbours
from pyvrp.solve import SolveParams
from ortools.sat.python import cp_model

path, T, seed = sys.argv[1], float(sys.argv[2]), int(sys.argv[3])
cfg = dict(region_max=120, master_cap=1.0, master_share=0.10, region='mix', adapt=True, share_min=0.02, share_max=0.30,
           first_master=0.05, pop_harvest=False, region_min_routes=1)
if len(sys.argv) > 4: cfg.update(json.loads(sys.argv[4]))
t0 = time.perf_counter(); el = lambda: time.perf_counter() - t0
data = pyvrp.read(path, round_func='dimacs')
n = data.num_clients; K = data.num_vehicles
try: D = np.asarray(data.distance_matrix(0))
except TypeError: D = np.asarray(data.distance_matrix())
xy = np.array([[data.location(i).x, data.location(i).y] for i in range(n + 1)], float)
nn = np.argsort(D[1:, 1:], axis=1)[:, 1:] + 1
params = SolveParams()
rng = RandomNumberGenerator(seed=seed)
ls = LocalSearch(data, rng, compute_neighbours(data, params.neighbourhood))
for op in params.node_ops: ls.add_node_operator(op(data))
for op in params.route_ops: ls.add_route_operator(op(data))
pm = PenaltyManager.init_from(data, params.penalty)
pop = Population(pyvrp.diversity.broken_pairs_distance, params.population)
init = [Solution.make_random(data, rng) for _ in range(params.population.min_pop_size)]

pool = {}; seen = set(); trace = []; bestc = [float('inf')]
log = dict(masters=0, master_improved=0, master_time=0.0, pool=0, iters=0)


def rlen(r):
    p = 0; c = 0
    for i in r: c += D[p, i]; p = i
    return int(c + D[p, 0])


def harvest(sol):
    if not sol.is_feasible(): return
    for r in sol.routes():
        v = tuple(int(i) for i in r.visits()); fp = (r.distance(), r.duration(), len(v), v[0], v[-1])
        if fp in seen: continue
        seen.add(fp); key = frozenset(v); d = int(r.distance())
        if key not in pool or pool[key][0] > d: pool[key] = (d, v)


def rec(sol):
    if sol.is_feasible() and sol.distance() < bestc[0] - 0.5:
        bestc[0] = sol.distance(); trace.append((round(el(), 3), int(sol.distance())))


shapes = ['cen', 'ang', 'cust']; ks = [0]


def pick_region(inc, rmax):
    shape = cfg['region']
    if shape == 'mix': shape = shapes[ks[0] % 3]; ks[0] += 1
    R = len(inc); s0 = int(rng.randint(R))
    if shape == 'cen':
        cen = np.array([xy[list(r)].mean(0) for r in inc]); order = list(np.argsort(np.linalg.norm(cen - cen[s0], axis=1)))
    elif shape == 'ang':
        cen = np.array([xy[list(r)].mean(0) for r in inc]) - xy[0]; ang = np.arctan2(cen[:, 1], cen[:, 0])
        order = list(np.argsort(np.abs((ang - ang[s0] + np.pi) % (2 * np.pi) - np.pi)))
    else:
        where = {i: k for k, r in enumerate(inc) for i in r}
        u = int(rng.randint(n)) + 1; order = [where[u]]; got = {where[u]}
        for v in nn[u - 1]:
            k = where[int(v)]
            if k not in got: got.add(k); order.append(k)
            if len(order) >= R: break
    reg, nS = [], 0
    for k in order:
        k = int(k)
        if len(reg) >= cfg['region_min_routes'] and nS + len(inc[k]) > rmax: break
        reg.append(k); nS += len(inc[k])
    return reg


def local_master(best, cap):
    inc = [tuple(int(i) for i in r.visits()) for r in best.routes()]
    reg = pick_region(inc, cfg['region_max'])
    if len(reg) < 2: return None
    S = set().union(*[set(inc[k]) for k in reg])
    sub = [(key, d, v) for key, (d, v) in pool.items() if key <= S]
    m = cp_model.CpModel(); y = [m.NewBoolVar('') for _ in sub]; cov = {i: [] for i in S}
    for k, (key, d, v) in enumerate(sub):
        for i in key: cov[i].append(y[k])
    if any(not cov[i] for i in S): return None
    for i in S: m.AddExactlyOne(cov[i])
    m.Add(sum(y) <= K - (len(inc) - len(reg)))
    m.Minimize(sum(int(d) * y[k] for k, (key, d, v) in enumerate(sub)))
    regset = {frozenset(inc[k]) for k in reg}
    for k, (key, d, v) in enumerate(sub): m.AddHint(y[k], key in regset)
    sv = cp_model.CpSolver(); sv.parameters.num_workers = 1; sv.parameters.linearization_level = 2
    sv.parameters.max_time_in_seconds = cap; sv.parameters.random_seed = seed
    st = sv.Solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE): return None
    chosen = [list(v) for k, (key, d, v) in enumerate(sub) if sv.Value(y[k])]
    rs = set(reg); new = [list(inc[k]) for k in range(len(inc)) if k not in rs] + chosen
    if len(new) > K or sum(rlen(r) for r in new) >= sum(rlen(list(r)) for r in inc): return None
    sol = Solution(data, new)
    return sol if sol.is_feasible() else None


class PathGA(GeneticAlgorithm):
    def _improve_offspring(self, sol):
        sol = self._search(sol, self._cost_evaluator)
        self._pop.add(sol, self._cost_evaluator); self._pm.register(sol)
        harvest(sol)
        if self._cost_evaluator.cost(sol) < self._cost_evaluator.cost(self._best): self._best = sol; rec(sol)
        if not sol.is_feasible() and self._rng.rand() < self._params.repair_probability:
            sol = self._search(sol, self._pm.booster_cost_evaluator())
            if sol.is_feasible():
                self._pop.add(sol, self._cost_evaluator); self._pm.register(sol); harvest(sol)
            if self._cost_evaluator.cost(sol) < self._cost_evaluator.cost(self._best): self._best = sol; rec(sol)

    def run_path(self, T):
        share = cfg['master_share']; next_master = cfg['first_master'] * T
        it_ni = 1
        for s in self._initial_solutions: self._pop.add(s, self._cost_evaluator)
        while el() < T:
            log['iters'] += 1
            if it_ni == self._params.nb_iter_no_improvement:
                it_ni = 1; self._pop.clear()
                for s in self._initial_solutions: self._pop.add(s, self._cost_evaluator)
            cb = self._cost_evaluator.cost(self._best)
            parents = self._pop.select(self._rng, self._cost_evaluator)
            off = self._crossover(parents, self._data, self._cost_evaluator, self._rng)
            self._improve_offspring(off)
            it_ni = 1 if self._cost_evaluator.cost(self._best) < cb else it_ni + 1
            if self._best.is_feasible() and el() >= next_master and T - el() > 0.2:
                ts = el(); ce = self._cost_evaluator
                new = local_master(self._best, min(cfg['master_cap'], T - ts - 0.05))
                ok = False
                if new is not None:
                    p2 = self._search(new, ce)
                    if p2.is_feasible() and ce.cost(p2) < ce.cost(new): new = p2
                    self._pop.add(new, ce); harvest(new)
                    if ce.cost(new) < ce.cost(self._best):
                        self._best = new; rec(new); ok = True; log['master_improved'] += 1; it_ni = 1
                dt = el() - ts; log['masters'] += 1; log['master_time'] += dt
                if cfg['adapt']: share = min(cfg['share_max'], share * 1.3) if ok else max(cfg['share_min'], share * 0.93)
                next_master = el() + max(0.02, dt * (1 - share) / share)
        return self._best


ga = PathGA(data, pm, rng, pop, ls, srex, init, params=params.genetic)
best = ga.run_path(T)
routes = [[int(i) for i in r.visits()] for r in best.routes()] if best.is_feasible() else None
log['pool'] = len(pool); log['master_time'] = round(log['master_time'], 2)
print(json.dumps(dict(routes=routes, time=el(), trace=trace, info=log)))
