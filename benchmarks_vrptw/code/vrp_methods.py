"""PATH_Benchmarks / VRPTW methods.
DIMACS convention: distance-only objective, distances truncated to one decimal (integer x10), fleet <= K.
Every method returns (routes | None, elapsed_s, info, trace) where trace = [(t, cost), ...] of best-so-far feasible cost."""
import time, math, numpy as np, pyvrp
from pyvrp.stop import MaxRuntime
from ortools.sat.python import cp_model


def load(path):
    data = pyvrp.read(path, round_func='dimacs')
    D = np.asarray(data.distance_matrix(0)); T = np.asarray(data.duration_matrix(0))
    n = data.num_clients
    C = data.clients(); vt = data.vehicle_type(0)
    assert all(c.location == i + 1 for i, c in enumerate(C))
    q = [0] + [int(c.delivery[0]) for c in C]
    e = [int(vt.tw_early)] + [int(c.tw_early) for c in C]
    l = [int(vt.tw_late)] + [int(c.tw_late) for c in C]
    s = [0] + [int(c.service_duration) for c in C]
    xy = np.array([[data.location(i).x, data.location(i).y] for i in range(n + 1)], float)
    return dict(data=data, D=D, T=T, n=n, q=q, e=e, l=l, s=s, xy=xy,
                Q=int(vt.capacity[0]), K=data.num_vehicles)


def visits(r):
    return [a.idx + 1 for a in r if a.is_client()]   # pyvrp 0.14: activity idx is the 0-based client index


def route_len(P, r):
    D = P['D']; p = 0; c = 0
    for i in r: c += D[p, i]; p = i
    return c + D[p, 0]


def sol_cost(P, routes):
    return int(sum(route_len(P, r) for r in routes))


def route_ok(P, r):
    T, q, e, l, s = P['T'], P['q'], P['e'], P['l'], P['s']
    if sum(q[i] for i in r) > P['Q']: return False
    t, p = e[0], 0
    for i in r:
        t = max(t + T[p, i], e[i])
        if t > l[i]: return False
        t += s[i]; p = i
    return t + T[p, 0] <= l[0]


def check(P, routes):
    """independent feasibility check: cover, fleet, capacity, time windows, depot return"""
    routes = [r for r in routes if r]
    seen = sorted(i for r in routes for i in r)
    if seen != list(range(1, P['n'] + 1)): return 'cover'
    if len(routes) > P['K']: return 'fleet'
    T, q, e, l, s = P['T'], P['q'], P['e'], P['l'], P['s']
    for r in routes:
        if sum(q[i] for i in r) > P['Q']: return 'cap'
        t, p = e[0], 0
        for i in r:
            t = max(t + T[p, i], e[i])
            if t > l[i]: return 'tw'
            t += s[i]; p = i
        if t + T[p, 0] > l[0]: return 'depot'
    return None


class Tracer:
    def __init__(self, t0=None):
        self.t0 = time.perf_counter() if t0 is None else t0; self.tr = []; self.best = math.inf
    def el(self): return time.perf_counter() - self.t0
    def __call__(self, c, t=None):
        if c < self.best - 0.5:
            self.best = c; self.tr.append((round(self.el() if t is None else t, 3), int(c)))


def pv_routes(sol):
    return [visits(r) for r in sol.routes()]


# ------------------------------------------------------------------ PyVRP ILS (v0.14.1), unmodified
class _BestCB(pyvrp.IteratedLocalSearchCallbacks):
    def __init__(self, tracer): self.tracer = tracer
    def on_iteration(self, current, candidate, best, cost_evaluator): pass
    def on_best(self, best):
        if best.is_feasible(): self.tracer(best.distance())


def run_pyvrp(P, T_lim, seed=0, cfg=None, tracer=None):
    tracer = tracer or Tracer()
    params = pyvrp.SolveParams(ils=pyvrp.IteratedLocalSearchParams(callbacks=_BestCB(tracer)))
    res = pyvrp.solve(P['data'], MaxRuntime(max(0.01, T_lim - tracer.el())), seed=seed, collect_stats=False, params=params)
    best = res.best
    routes = pv_routes(best) if best.is_feasible() else None
    if routes: tracer(sol_cost(P, routes))
    return routes, tracer.el(), {}, tracer.tr


# ------------------------------------------------------------------ CP-SAT (arc model), warm-started
def run_cpsat(P, T_lim, seed=0, cfg=None):
    """Warm start: PyVRP ILS for ws*T, then the CP-SAT arc model (AddMultipleCircuit, time + load propagation, fleet <= K)
    hinted with that solution, for the remaining time, 1 worker. Arcs: k nearest feasible successors per node + all depot
    arcs + every hinted arc (exact model when knn=0)."""
    cfg = cfg or {}; ws = cfg.get('ws', 0.5); knn = cfg.get('knn', 40)
    tracer = Tracer(); hint = None
    if ws > 0:
        hint, _, _, _ = run_pyvrp(P, ws * T_lim, seed=seed, tracer=tracer)
    n, D, Tm, q, e, l, s, Q, K = P['n'], P['D'], P['T'], P['q'], P['e'], P['l'], P['s'], P['Q'], P['K']
    hint_arcs = set()
    if hint:
        for r in hint:
            p = 0
            for i in r: hint_arcs.add((p, i)); p = i
            hint_arcs.add((p, 0))
    m = cp_model.CpModel(); arcs, x = [], {}
    for i in range(n + 1):
        cand = []
        for j in range(n + 1):
            if i == j: continue
            if i and j and (e[i] + s[i] + Tm[i, j] > l[j] or q[i] + q[j] > Q): continue
            if i == 0 and e[0] + Tm[0, j] > l[j]: continue
            cand.append(j)
        if knn and i:
            cand = sorted(cand, key=lambda j: D[i, j])
            keep = set(cand[:knn]) | {0} | {j for (a, j) in hint_arcs if a == i}
            cand = [j for j in cand if j in keep]
        for j in cand:
            v = m.NewBoolVar(''); x[i, j] = v; arcs.append((i, j, v))
    for (a, b) in hint_arcs:   # make sure hinted arcs exist (e.g. into depot)
        if (a, b) not in x:
            v = m.NewBoolVar(''); x[a, b] = v; arcs.append((a, b, v))
    for j in range(1, n + 1):  # keep the depot->j / j->depot arcs so every customer has a route
        for (a, b) in ((0, j), (j, 0)):
            if (a, b) not in x:
                v = m.NewBoolVar(''); x[a, b] = v; arcs.append((a, b, v))
    m.AddMultipleCircuit(arcs)
    t = [m.NewIntVar(e[i], l[i], f't{i}') for i in range(n + 1)]
    L = [m.NewIntVar(q[i], Q, f'L{i}') for i in range(n + 1)]
    for (i, j), v in x.items():
        if j == 0:
            if i: m.Add(t[i] + s[i] + int(Tm[i, 0]) <= l[0]).OnlyEnforceIf(v)
            continue
        if i == 0:
            m.Add(t[j] >= e[0] + int(Tm[0, j])).OnlyEnforceIf(v)
        else:
            m.Add(t[j] >= t[i] + s[i] + int(Tm[i, j])).OnlyEnforceIf(v)
            m.Add(L[j] >= L[i] + q[j]).OnlyEnforceIf(v)
    m.Add(sum(x[0, j] for j in range(1, n + 1) if (0, j) in x) <= K)
    m.Minimize(sum(int(D[i, j]) * v for (i, j), v in x.items()))
    if hint:
        for (i, j), v in x.items(): m.AddHint(v, (i, j) in hint_arcs)
        for r in hint:
            tt, p, ld = e[0], 0, 0
            for i in r:
                tt = max(tt + Tm[p, i], e[i]); ld += q[i]
                m.AddHint(t[i], int(tt)); m.AddHint(L[i], int(ld)); tt += s[i]; p = i
    sv = cp_model.CpSolver(); prm = sv.parameters
    prm.num_workers = 1; prm.random_seed = seed
    if cfg.get('lns_only') and hint: prm.use_lns_only = True
    prm.max_time_in_seconds = max(0.1, T_lim - tracer.el())

    class CB(cp_model.CpSolverSolutionCallback):
        def __init__(s_): super().__init__()
        def on_solution_callback(s_): tracer(s_.ObjectiveValue())
    st = sv.Solve(m, CB())
    info = dict(status=sv.StatusName(st), bound=sv.BestObjectiveBound(), arcs=len(x))
    routes = hint
    if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        succ = {i: j for (i, j), v in x.items() if sv.Value(v)}
        rr = []
        for (i, j), v in x.items():
            if i == 0 and sv.Value(v):
                r, c = [], j
                while c != 0: r.append(c); c = succ[c]
                rr.append(r)
        if routes is None or sol_cost(P, rr) <= sol_cost(P, routes): routes = rr
    return routes, tracer.el(), info, tracer.tr


# ------------------------------------------------------------------ OR-Tools Routing (guided local search)
def run_ortools(P, T_lim, seed=0, cfg=None):
    """OR-Tools routing solver, GLS. It has no seed parameter, so the seed permutes the customer order."""
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2
    cfg = cfg or {}; tracer = Tracer()
    n, D, Tm, q, e, l, s, Q, K = P['n'], P['D'], P['T'], P['q'], P['e'], P['l'], P['s'], P['Q'], P['K']
    perm = [0] + (list(np.random.default_rng(seed).permutation(np.arange(1, n + 1))) if seed else list(range(1, n + 1)))
    perm = [int(v) for v in perm]
    Dm = [[int(D[a, b]) for b in perm] for a in perm]
    Tt = [[int(Tm[a, b] + s[a]) for b in perm] for a in perm]
    man = pywrapcp.RoutingIndexManager(n + 1, K, 0)
    R = pywrapcp.RoutingModel(man)
    dc = R.RegisterTransitMatrix(Dm); R.SetArcCostEvaluatorOfAllVehicles(dc)
    tc = R.RegisterTransitMatrix(Tt)
    R.AddDimension(tc, l[0], l[0], False, 'Time'); td = R.GetDimensionOrDie('Time')
    for k in range(1, n + 1):
        td.CumulVar(man.NodeToIndex(k)).SetRange(e[perm[k]], l[perm[k]])
    for v in range(K):
        td.CumulVar(R.Start(v)).SetRange(e[0], l[0]); td.CumulVar(R.End(v)).SetRange(e[0], l[0])
    qc = R.RegisterUnaryTransitVector([q[a] for a in perm])
    R.AddDimensionWithVehicleCapacity(qc, 0, [Q] * K, True, 'Cap')
    sp = pywrapcp.DefaultRoutingSearchParameters()
    sp.first_solution_strategy = getattr(routing_enums_pb2.FirstSolutionStrategy, cfg.get('first', 'PARALLEL_CHEAPEST_INSERTION'))
    sp.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    sp.time_limit.FromMilliseconds(int(1000 * max(0.1, T_lim - tracer.el())))
    R.AddAtSolutionCallback(lambda: tracer(R.CostVar().Value()))
    sol = R.SolveWithParameters(sp)
    if sol is None: return None, tracer.el(), dict(status=R.status()), tracer.tr
    routes = []
    for v in range(K):
        i = sol.Value(R.NextVar(R.Start(v))); r = []
        while not R.IsEnd(i): r.append(perm[man.IndexToNode(i)]); i = sol.Value(R.NextVar(i))
        if r: routes.append(r)
    tracer(sol_cost(P, routes))
    return routes, tracer.el(), {}, tracer.tr


# ------------------------------------------------------------------ Solomon (1987) I1 insertion heuristic ("rules")
def run_i1(P, T_lim=None, seed=0, cfg=None):
    """Sequential insertion I1, best over Solomon's parameter grid and both seed rules (deterministic)."""
    tracer = Tracer()
    n, D, Tm, q, e, l, s, Q, K = P['n'], P['D'], P['T'], P['q'], P['e'], P['l'], P['s'], P['Q'], P['K']
    best = None
    grid = [(mu, lam, a1) for mu in (1.0,) for lam in (1.0, 2.0) for a1 in (0.0, 0.5, 1.0)]
    for seedrule in ('far', 'due'):
        for mu, lam, a1 in grid:
            a2 = 1 - a1; un = set(range(1, n + 1)); routes = []
            while un:
                c0 = max(un, key=(lambda i: D[0, i]) if seedrule == 'far' else (lambda i: -l[i]))
                r = [c0]; un.discard(c0); load = q[c0]
                while True:
                    # schedule of r: arrival a[k], latest start z[k]
                    nodes = [0] + r + [0]; m_ = len(nodes); st = [0.0] * m_; st[0] = e[0]
                    for k in range(1, m_):
                        st[k] = max(st[k - 1] + s[nodes[k - 1]] + Tm[nodes[k - 1], nodes[k]], e[nodes[k]])
                    z = [0.0] * m_; z[-1] = l[0]
                    for k in range(m_ - 2, -1, -1):
                        z[k] = min(l[nodes[k]], z[k + 1] - Tm[nodes[k], nodes[k + 1]] - s[nodes[k]])
                    bestu = None
                    for u in un:
                        if load + q[u] > Q: continue
                        b1 = None
                        for k in range(m_ - 1):
                            i, j = nodes[k], nodes[k + 1]
                            au = max(st[k] + s[i] + Tm[i, u], e[u])
                            if au > l[u]: continue
                            aj = max(au + s[u] + Tm[u, j], e[j])
                            if aj > z[k + 1]: continue
                            c11 = D[i, u] + D[u, j] - mu * D[i, j]; c12 = aj - st[k + 1]
                            c1 = a1 * c11 + a2 * c12
                            if b1 is None or c1 < b1[0]: b1 = (c1, k)
                        if b1 is None: continue
                        c2 = lam * D[0, u] - b1[0]
                        if bestu is None or c2 > bestu[0]: bestu = (c2, u, b1[1])
                    if bestu is None: break
                    _, u, k = bestu; r.insert(k, u); un.discard(u); load += q[u]
                routes.append(r)
            if len(routes) <= K and check(P, routes) is None:
                c = sol_cost(P, routes); tracer(c)
                if best is None or c < best[0]: best = (c, routes)
    return (best[1] if best else None), tracer.el(), {}, tracer.tr


# ------------------------------------------------------------------ PATH v6
from pyvrp import RandomNumberGenerator, Solution
from pyvrp.PenaltyManager import PenaltyManager
from pyvrp.RingBuffer import RingBuffer
from pyvrp.search import LocalSearch, PerturbationManager, compute_neighbours

PATH_DEFAULT = dict(region_max=120, master_cap=1.0, master_share=0.10, harvest_tol=0.03, region='cen',
                    adapt=False, share_min=0.03, share_max=0.30, first_master=0.05, end_frac=0.0, end_mult=2.0, harvest='tol', accept='lahc', a0=1.0, a1=0.01, harvest_start=0.0, inject='curr', region_min_routes=1)


def run_path(P, T_lim, seed=0, cfg=None):
    """PATH: pathway = feasible route. One conflict hyperlink per customer (exactly once) + a fleet hyperlink (<= K).
    A persistent route-generating search (PyVRP's ILS loop, inline, no restarts) feeds the route bank; periodically a
    LOCAL hypergraph master (CP-SAT, exact set partition of a region of the incumbent over the banked routes) recombines
    pathways; improvements are polished by exhaustive local search and injected into the running search.
    v6 knobs: region shape (cen | ang | cust | mix), adaptive master share, larger regions in the final phase."""
    c = dict(PATH_DEFAULT); c.update(cfg or {})
    tracer = Tracer(); el = tracer.el
    data = P['data']; params = pyvrp.SolveParams(); rng = RandomNumberGenerator(seed=seed)
    ls = LocalSearch(data, rng, compute_neighbours(data, params.neighbourhood), PerturbationManager(params.perturbation))
    for op in params.operators:
        if op.supports(data): ls.add_operator(op(data))
    pm = PenaltyManager(params.penalty.midpoint_penalties(data), params.penalty)
    init = ls(Solution.make_random(data, rng), pm.max_cost_evaluator(), exhaustive=True)
    ilsp = params.ils; history = RingBuffer(ilsp.history_length)
    pool = {}; seen = set(); xy = P['xy']; D = P['D']; K = P['K']
    nn = np.argsort(D[1:, 1:], axis=1)[:, 1:] + 1     # customer -> nearest customers
    log = dict(masters=0, master_improved=0, master_time=0.0, pool=0, iters=0, polish_gain=0)
    share = c['master_share']; shapes = ['cen', 'ang', 'cust']; kshape = [0]

    def harvest(sol):
        for r in sol.routes():
            fp = (r.distance(), r.duration(), r.num_clients(), r.delivery()[0])
            if fp in seen: continue
            seen.add(fp)
            if not r.is_feasible(): continue
            v = tuple(visits(r)); key = frozenset(v); d = r.distance()
            if key not in pool or pool[key][0] > d: pool[key] = (d, v)

    def pick_region(inc, rmax):
        shape = c['region']
        if shape == 'mix': shape = shapes[kshape[0] % 3]; kshape[0] += 1
        R = len(inc)
        if shape == 'cen':
            cen = np.array([xy[r].mean(0) for r in inc]); s0 = int(rng.randint(R))
            order = list(np.argsort(np.linalg.norm(cen - cen[s0], axis=1)))
        elif shape == 'ang':
            cen = np.array([xy[r].mean(0) for r in inc]) - xy[0]
            ang = np.arctan2(cen[:, 1], cen[:, 0]); s0 = int(rng.randint(R))
            dif = np.abs((ang - ang[s0] + np.pi) % (2 * np.pi) - np.pi)
            order = list(np.argsort(dif))
        else:  # cust: routes met when walking out from a random customer through its nearest neighbours
            where = {}
            for k, r in enumerate(inc):
                for i in r: where[i] = k
            u = int(rng.randint(P['n'])) + 1; order = [where[u]]; got = {where[u]}
            for v in nn[u - 1]:
                k = where[int(v)]
                if k not in got: got.add(k); order.append(k)
                if len(order) >= R: break
        reg, nS = [], 0
        for k in order:
            k = int(k)
            if len(reg) >= c['region_min_routes'] and nS + len(inc[k]) > rmax: break
            reg.append(k); nS += len(inc[k])
        return reg

    def local_master(best, cap, rmax):
        inc = [visits(r) for r in best.routes()]
        reg = pick_region(inc, rmax)
        if len(reg) < 2: return None
        S = set().union(*[set(inc[k]) for k in reg])
        sub = [(key, d, v) for key, (d, v) in pool.items() if key <= S]
        m = cp_model.CpModel(); y = [m.NewBoolVar('') for _ in sub]; cov = {i: [] for i in S}
        for k, (key, d, v) in enumerate(sub):
            for i in key: cov[i].append(y[k])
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
        rs = set(reg); new = [inc[k] for k in range(len(inc)) if k not in rs] + chosen
        if len(new) > K or sol_cost(P, new) >= sol_cost(P, inc): return None
        sol = Solution(data, [[i - 1 for i in r] for r in new])
        return sol if sol.is_feasible() else None

    best = curr = init; iters_ni = 0; next_master = c['first_master'] * T_lim; unit = [None]
    if best.is_feasible(): tracer(best.distance())
    while el() < T_lim:
        log['iters'] += 1
        if c['accept'] != 'sa' and iters_ni == ilsp.num_iters_no_improvement:
            history.clear(); curr = best; iters_ni = 0
        cost_eval = pm.cost_evaluator()
        hv = c['harvest'] if el() >= c['harvest_start'] * T_lim else 'off'
        cand = ls(curr, cost_eval, exhaustive=False); pm.register(cand)
        iters_ni += 1
        if cost_eval.cost(cand) < cost_eval.cost(best):
            best = cand; iters_ni = 0
            if ilsp.exhaustive_on_best:
                c2 = ls(cand, cost_eval, exhaustive=True)
                if c2.is_feasible(): best = cand = c2
            if hv != 'off': harvest(best)
            if best.is_feasible(): tracer(best.distance())
        cand_cost = cost_eval.penalised_cost(cand); curr_cost = cost_eval.penalised_cost(curr)
        if hv == 'tol' and best.is_feasible() and cand_cost <= (1 + c['harvest_tol']) * cost_eval.cost(best): harvest(cand)
        if c['accept'] == 'sa':   # Metropolis acceptance, geometric cooling over the clock (unit = best cost / n)
            if unit[0] is None and best.is_feasible(): unit[0] = best.distance() / P['n']
            u0 = unit[0] if unit[0] is not None else curr_cost / P['n']
            temp = c['a0'] * (c['a1'] / c['a0']) ** (el() / T_lim) * u0
            dd = cand_cost - curr_cost
            if dd <= 0 or rng.rand() < math.exp(-dd / max(1e-9, temp)):
                curr = cand; curr_cost = cand_cost
                if hv == 'acc' and best.is_feasible() and cand_cost <= (1 + c['harvest_tol']) * cost_eval.cost(best): harvest(cand)
        else:
            late_cost = cost_eval.penalised_cost(init)
            if (late := history.peek()) is not None: late_cost = cost_eval.penalised_cost(late)
            if cand_cost < late_cost or cand_cost < curr_cost:
                curr = cand; curr_cost = cand_cost
                if hv == 'acc' and best.is_feasible() and cand_cost <= (1 + c['harvest_tol']) * cost_eval.cost(best): harvest(cand)
            if curr_cost < late_cost or late is None: history.append(curr)
            else: history.skip()
        if best.is_feasible() and el() >= next_master and T_lim - el() > 0.2:
            ts = el()
            rmax = c['region_max'] * (c['end_mult'] if c['end_frac'] and ts >= (1 - c['end_frac']) * T_lim else 1)
            new = local_master(best, min(c['master_cap'], T_lim - ts - 0.05), rmax)
            if new is not None:
                cb = cost_eval.cost(new); p2 = ls(new, cost_eval, exhaustive=True)
                if p2.is_feasible() and cost_eval.cost(p2) < cb: log['polish_gain'] += int(cb - cost_eval.cost(p2)); new = p2
            dt = el() - ts; log['masters'] += 1; log['master_time'] += dt
            ok = new is not None and cost_eval.cost(new) < cost_eval.cost(best)
            if ok:
                best = new; log['master_improved'] += 1; harvest(best); tracer(best.distance())
                if c['inject'] == 'curr': curr = new; iters_ni = 0
            if c['adapt']:
                share = min(c['share_max'], share * 1.3) if ok else max(c['share_min'], share * 0.93)
            next_master = el() + max(0.02, dt * (1 - share) / share)
    log['pool'] = len(pool); log['master_time'] = round(log['master_time'], 2)
    routes = pv_routes(best) if best.is_feasible() else None
    return routes, el(), log, tracer.tr


METHODS = dict(path=run_path, pyvrp=run_pyvrp, cpsat=run_cpsat, ortools=run_ortools, i1=run_i1)


# ------------------------------------------------------------------ Simulated annealing over the PyVRP neighbourhood
def run_sa(P, T_lim, seed=0, cfg=None):
    """SA: candidate = perturbation + local search (PyVRP's operators, same neighbourhood as the ILS); Metropolis acceptance
    on the penalised cost with geometric cooling over the wall clock, temperature in units of (best cost / n):
    temp(t) = a0 * (a1/a0)^(t/T) * best/n."""
    c = dict(a0=0.2, a1=0.002); c.update(cfg or {})
    tracer = Tracer(); el = tracer.el
    data = P['data']; params = pyvrp.SolveParams(); rng = RandomNumberGenerator(seed=seed)
    ls = LocalSearch(data, rng, compute_neighbours(data, params.neighbourhood), PerturbationManager(params.perturbation))
    for op in params.operators:
        if op.supports(data): ls.add_operator(op(data))
    pm = PenaltyManager(params.penalty.midpoint_penalties(data), params.penalty)
    best = curr = ls(Solution.make_random(data, rng), pm.max_cost_evaluator(), exhaustive=True)
    if best.is_feasible(): tracer(best.distance())
    unit = None; it = 0; acc = 0
    while el() < T_lim:
        it += 1; ce = pm.cost_evaluator()
        cand = ls(curr, ce, exhaustive=False); pm.register(cand)
        if ce.cost(cand) < ce.cost(best):
            c2 = ls(cand, ce, exhaustive=True)
            if c2.is_feasible(): cand = c2
            best = cand; tracer(best.distance())
        if unit is None and best.is_feasible(): unit = best.distance() / P['n']
        u0 = unit if unit is not None else ce.penalised_cost(curr) / P['n']
        temp = c['a0'] * (c['a1'] / c['a0']) ** (el() / T_lim) * u0
        d = ce.penalised_cost(cand) - ce.penalised_cost(curr)
        if d <= 0 or rng.rand() < math.exp(-d / max(1e-9, temp)): curr = cand; acc += 1
    routes = pv_routes(best) if best.is_feasible() else None
    return routes, el(), dict(iters=it, accepted=acc), tracer.tr


METHODS['sa'] = run_sa
