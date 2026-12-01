//! Capacitated routing with optional time windows: ruin-and-recreate search that also
//! returns a bounded pool of distinct feasible routes for PATH's exact route-bank master.
//!
//! Search follows the slack-induction-by-string-removal idea (adjacent string ruin, blinking
//! greedy recreate, simulated-annealing acceptance). Every route in every reported solution
//! obeys capacity and time windows; only the fleet limit may be exceeded, and that excess is
//! charged lexicographically before distance. Python revalidates every returned route.
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

const INF: i64 = i64::MAX / 8;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub schema_version: u32,
    pub n: usize,
    pub dist: Vec<i64>,
    pub demand: Vec<i64>,
    pub capacity: i64,
    #[serde(default)]
    pub ready: Vec<i64>,
    #[serde(default)]
    pub due: Vec<i64>,
    #[serde(default)]
    pub service: Vec<i64>,
    pub max_vehicles: usize,
    #[serde(default)]
    pub routes: Vec<Vec<usize>>,
    pub seed: u64,
    pub workers: usize,
    pub time_limit_ms: u64,
    pub temperature_start: f64,
    pub temperature_end: f64,
    pub pool_limit: usize,
}

#[derive(Serialize)]
pub struct Response {
    pub schema_version: u32,
    pub routes: Vec<Vec<usize>>,
    pub distance: i64,
    pub excess_vehicles: usize,
    pub iterations: u64,
    pub accepted: u64,
    pub pool: Vec<(Vec<usize>, i64)>,
    pub workers: usize,
    pub proof_scope: &'static str,
}

struct Inst {
    n: usize,
    d: Vec<i64>,
    q: Vec<i64>,
    cap: i64,
    a: Vec<i64>,
    b: Vec<i64>,
    s: Vec<i64>,
    near: Vec<Vec<usize>>,
    penalty: i64,
    fleet: usize,
    tw: bool,
    symmetric: bool,
}

impl Inst {
    #[inline]
    fn d(&self, i: usize, j: usize) -> i64 {
        self.d[i * self.n + j]
    }
}

#[derive(Clone, Debug, PartialEq)]
struct Route {
    c: Vec<usize>,
    load: i64,
    dist: i64,
    start: Vec<i64>,  // service start per position
    latest: Vec<i64>, // latest feasible service start per position
}

impl Route {
    fn new(inst: &Inst, c: Vec<usize>) -> Option<Route> {
        let mut r = Route {
            c,
            load: 0,
            dist: 0,
            start: vec![],
            latest: vec![],
        };
        if r.refresh(inst) { Some(r) } else { None }
    }
    /// Recompute load, distance and schedule; false if any rule is violated.
    fn refresh(&mut self, inst: &Inst) -> bool {
        let m = self.c.len();
        self.load = self.c.iter().map(|&v| inst.q[v]).sum();
        let mut dist = 0;
        let mut prev = 0;
        let mut t = inst.a[0];
        self.start.resize(m, 0);
        self.latest.resize(m, 0);
        for k in 0..m {
            let v = self.c[k];
            dist += inst.d(prev, v);
            t = (t + inst.s[prev] + inst.d(prev, v)).max(inst.a[v]);
            if t > inst.b[v] {
                return false;
            }
            self.start[k] = t;
            prev = v;
        }
        dist += inst.d(prev, 0);
        if m > 0 && t + inst.s[prev] + inst.d(prev, 0) > inst.b[0] {
            return false;
        }
        self.dist = dist;
        let mut next_latest = inst.b[0];
        let mut next = 0;
        for k in (0..m).rev() {
            let v = self.c[k];
            let l = inst.b[v].min(next_latest - inst.s[v] - inst.d(v, next));
            self.latest[k] = l;
            next_latest = l;
            next = v;
        }
        self.load <= inst.cap
    }
    /// Distance delta of inserting v before position k (k == len means before the depot), if feasible.
    #[inline]
    fn insertion(&self, inst: &Inst, v: usize, k: usize) -> Option<i64> {
        let (p, tp) = if k == 0 {
            (0, inst.a[0])
        } else {
            (self.c[k - 1], self.start[k - 1])
        };
        let (nx, ln) = if k == self.c.len() {
            (0, inst.b[0])
        } else {
            (self.c[k], self.latest[k])
        };
        let t = (tp + inst.s[p] + inst.d(p, v)).max(inst.a[v]);
        if t > inst.b[v] || t + inst.s[v] + inst.d(v, nx) > ln {
            return None;
        }
        Some(inst.d(p, v) + inst.d(v, nx) - inst.d(p, nx))
    }
}

#[derive(Clone, Debug, PartialEq)]
struct Sol {
    routes: Vec<Route>,
    of: Vec<usize>, // route index of each customer (usize::MAX = unassigned)
}

impl Sol {
    fn reuse_from(&mut self, source: &Self) {
        self.routes.truncate(source.routes.len());
        for (i, route) in source.routes.iter().enumerate() {
            if let Some(target) = self.routes.get_mut(i) {
                target.c.clone_from(&route.c);
                target.start.clone_from(&route.start);
                target.latest.clone_from(&route.latest);
                target.load = route.load;
                target.dist = route.dist;
            } else {
                self.routes.push(route.clone());
            }
        }
        self.of.clone_from(&source.of);
    }

    fn distance(&self) -> i64 {
        self.routes.iter().map(|r| r.dist).sum()
    }
    fn used(&self) -> usize {
        self.routes.iter().filter(|r| !r.c.is_empty()).count()
    }
    fn cost(&self, inst: &Inst, fleet: usize) -> i64 {
        self.distance() + inst.penalty * self.used().saturating_sub(fleet) as i64
    }
    fn compact(&mut self) {
        self.routes.retain(|r| !r.c.is_empty());
        for (k, r) in self.routes.iter().enumerate() {
            for &v in &r.c {
                self.of[v] = k;
            }
        }
    }
}

struct Rng(u64);
impl Rng {
    fn u64(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }
    fn below(&mut self, n: usize) -> usize {
        (self.u64() % n.max(1) as u64) as usize
    }
    fn unit(&mut self) -> f64 {
        (self.u64() >> 11) as f64 / (1u64 << 53) as f64
    }
}

fn ruin(inst: &Inst, sol: &mut Sol, rng: &mut Rng, removed: &mut Vec<usize>) {
    const CBAR: f64 = 10.0;
    const LMAX: f64 = 10.0;
    let customers = inst.n - 1;
    let nonempty = sol.used().max(1);
    let avg = customers as f64 / nonempty as f64;
    let ls_max = LMAX.min(avg);
    let ks_max = 4.0 * CBAR / (1.0 + ls_max) - 1.0;
    let ks = (rng.unit() * ks_max).floor() as usize + 1;
    let seed = 1 + rng.below(customers);
    let mut ruined: Vec<usize> = Vec::new();
    for &c in &inst.near[seed] {
        if ruined.len() >= ks {
            break;
        }
        let t = sol.of[c];
        if t == usize::MAX || ruined.contains(&t) {
            continue;
        }
        let route = &mut sol.routes[t];
        let len = route.c.len();
        let lmax_t = (len as f64).min(ls_max);
        let l = ((rng.unit() * lmax_t).floor() as usize + 1).min(len);
        let pos = route.c.iter().position(|&x| x == c).unwrap();
        // choose a window of length l containing pos
        let lo = pos.saturating_sub(l - 1);
        let hi = pos.min(len - l);
        let begin = lo + rng.below(hi - lo + 1);
        for v in route.c.drain(begin..begin + l) {
            sol.of[v] = usize::MAX;
            removed.push(v);
        }
        route.refresh(inst);
        ruined.push(t);
    }
}

fn recreate(inst: &Inst, sol: &mut Sol, rng: &mut Rng, removed: &mut Vec<usize>) {
    const BLINK: f64 = 0.01;
    // random, demand desc, far from depot desc, close to depot asc
    let order = rng.below(11);
    if order < 4 {
        for i in (1..removed.len()).rev() {
            let j = rng.below(i + 1);
            removed.swap(i, j);
        }
    } else if order < 8 {
        removed.sort_by_key(|&v| std::cmp::Reverse(inst.q[v]));
    } else if order < 10 {
        removed.sort_by_key(|&v| std::cmp::Reverse(inst.d(0, v)));
    } else {
        removed.sort_by_key(|&v| inst.d(0, v));
    }
    for &v in removed.iter() {
        let mut best: Option<(i64, usize, usize)> = None;
        for (t, r) in sol.routes.iter().enumerate() {
            if r.load + inst.q[v] > inst.cap {
                continue;
            }
            for k in 0..=r.c.len() {
                if rng.unit() < BLINK {
                    continue;
                }
                if let Some(delta) = r.insertion(inst, v, k)
                    && best.is_none_or(|(b, _, _)| delta < b)
                {
                    best = Some((delta, t, k));
                }
            }
        }
        // an empty vehicle is a candidate whenever the fleet allows it (distance objective)
        let open = sol.routes.iter().filter(|r| !r.c.is_empty()).count() < inst.fleet;
        if open && best.is_some_and(|(b, _, _)| inst.d(0, v) + inst.d(v, 0) < b) {
            best = None;
        }
        match best {
            Some((_, t, k)) => {
                sol.routes[t].c.insert(k, v);
                sol.routes[t].refresh(inst);
                sol.of[v] = t;
            }
            None => {
                // a direct depot-customer-depot route is feasible for every validated input
                let r = Route::new(inst, vec![v]).expect("single-customer route infeasible");
                sol.routes.push(r);
                sol.of[v] = sol.routes.len() - 1;
            }
        }
    }
    removed.clear();
    sol.compact();
}

/// Neighbour-list 2-opt descent on one route (symmetric distances, no time windows).
fn two_opt(inst: &Inst, r: &mut Route, pos: &mut [usize]) -> bool {
    const K: usize = 12;
    let mut t: Vec<usize> = Vec::with_capacity(r.c.len() + 2);
    t.push(0);
    t.extend_from_slice(&r.c);
    t.push(0);
    let m = t.len();
    if m < 5 {
        return false;
    }
    for (i, &v) in t.iter().enumerate().take(m - 1).skip(1) {
        pos[v] = i;
    }
    let mut any = false;
    let mut improved = true;
    let mut rounds = 0;
    while improved && rounds < 50 {
        improved = false;
        rounds += 1;
        for i in 0..m - 1 {
            let a = t[i];
            if a == 0 {
                continue;
            }
            for &c in inst.near[a].iter().take(K) {
                let j = pos[c];
                if j == usize::MAX || j >= m - 1 || t[j] != c {
                    continue;
                }
                let (lo, hi) = if j > i { (i, j) } else { (j, i) };
                if hi <= lo + 1 {
                    continue;
                }
                let (p, q, x, y) = (t[lo], t[lo + 1], t[hi], t[hi + 1]);
                let delta = inst.d(p, x) + inst.d(q, y) - inst.d(p, q) - inst.d(x, y);
                if delta < 0 {
                    t[lo + 1..=hi].reverse();
                    for (k, &v) in t.iter().enumerate().take(hi + 1).skip(lo + 1) {
                        pos[v] = k;
                    }
                    improved = true;
                    any = true;
                    break;
                }
            }
        }
    }
    for &v in &t[1..m - 1] {
        pos[v] = usize::MAX;
    }
    if any {
        r.c = t[1..m - 1].to_vec();
        r.refresh(inst);
    }
    any
}

fn polish(inst: &Inst, sol: &mut Sol, pos: &mut [usize]) {
    if inst.tw || !inst.symmetric {
        return;
    }
    for r in sol.routes.iter_mut() {
        two_opt(inst, r, pos);
    }
}

fn route_key(c: &[usize]) -> Vec<usize> {
    c.to_vec()
}

struct Shared {
    best: Option<(i64, Sol)>,
    pool: HashSet<Vec<usize>>,
    pool_out: Vec<(Vec<usize>, i64)>,
    iterations: u64,
    accepted: u64,
}

fn offer_pool(shared: &Mutex<Shared>, sol: &Sol, limit: usize) {
    let mut g = shared.lock().unwrap();
    for r in &sol.routes {
        if g.pool_out.len() >= limit {
            break;
        }
        let key = route_key(&r.c);
        if !r.c.is_empty() && g.pool.insert(key.clone()) {
            g.pool_out.push((key, r.dist));
        }
    }
}

struct WorkerConfig {
    fleet: usize,
    seed: u64,
    deadline: Instant,
    t0: f64,
    t1: f64,
    limit: usize,
}

fn worker(inst: &Inst, start: Sol, config: WorkerConfig, shared: &Mutex<Shared>) {
    let WorkerConfig {
        fleet,
        seed,
        deadline,
        t0,
        t1,
        limit,
    } = config;
    let mut rng = Rng(seed | 1);
    let mut cur = start;
    let mut cur_cost = cur.cost(inst, fleet);
    let mut best = cur.clone();
    let mut cand = cur.clone();
    let mut best_cost = cur_cost;
    let mut removed = Vec::new();
    let mut pos = vec![usize::MAX; inst.n];
    let long_routes = (inst.n - 1) as f64 / cur.used().max(1) as f64 > 50.0;
    let begin = Instant::now();
    let total = deadline
        .saturating_duration_since(begin)
        .as_secs_f64()
        .max(1e-6);
    let (mut it, mut acc) = (0u64, 0u64);
    let mut temp = t0;
    loop {
        if it % 64 == 0 {
            let now = Instant::now();
            if now >= deadline {
                break;
            }
            let frac = (now - begin).as_secs_f64() / total;
            temp = t0 * (t1 / t0).powf(frac.min(1.0));
        }
        it += 1;
        cand.reuse_from(&cur);
        ruin(inst, &mut cand, &mut rng, &mut removed);
        recreate(inst, &mut cand, &mut rng, &mut removed);
        if long_routes {
            // long tours: string reinsertion alone lacks crossing removal
            polish(inst, &mut cand, &mut pos);
        }
        let cost = cand.cost(inst, fleet);
        if (cost as f64) < cur_cost as f64 - temp * rng.unit().max(1e-300).ln() {
            std::mem::swap(&mut cur, &mut cand);
            cur_cost = cost;
            acc += 1;
            if cost < best_cost {
                polish(inst, &mut cur, &mut pos);
                cur_cost = cur.cost(inst, fleet);
                best.reuse_from(&cur);
                best_cost = cur_cost;
                offer_pool(shared, &best, limit);
            } else if acc % 50 == 0 {
                offer_pool(shared, &cur, limit);
            }
        }
    }
    offer_pool(shared, &best, usize::MAX);
    let mut g = shared.lock().unwrap();
    g.iterations += it;
    g.accepted += acc;
    if g.best.as_ref().is_none_or(|(c, _)| best_cost < *c) {
        g.best = Some((best_cost, best));
    }
}

pub fn solve(req: Request) -> Result<Response, String> {
    let n = req.n;
    if req.schema_version != 1 || n < 2 || req.dist.len() != n * n || req.demand.len() != n {
        return Err("invalid routing request dimensions".into());
    }
    if req.workers == 0 || req.workers > 1024 || req.max_vehicles == 0 {
        return Err("invalid worker or fleet setting".into());
    }
    if !(req.temperature_start > 0.0
        && req.temperature_end > 0.0
        && req.temperature_start.is_finite()
        && req.temperature_end.is_finite())
    {
        return Err("invalid temperatures".into());
    }
    let tw = !req.ready.is_empty();
    if tw && (req.ready.len() != n || req.due.len() != n || req.service.len() != n) {
        return Err("time-window vectors must have one entry per node".into());
    }
    if req.dist.iter().any(|&x| x < 0 || x > INF / (4 * n as i64))
        || req.demand.iter().any(|&x| x < 0)
        || req.capacity <= 0
    {
        return Err("distances, demands and capacity must be nonnegative and bounded".into());
    }
    let (a, b, s) = if tw {
        (req.ready.clone(), req.due.clone(), req.service.clone())
    } else {
        (vec![0; n], vec![INF; n], vec![0; n])
    };
    let mut near: Vec<Vec<usize>> = vec![vec![]; n];
    for (i, row) in near.iter_mut().enumerate().skip(1) {
        let mut v: Vec<usize> = (1..n).collect();
        v.sort_by_key(|&j| (req.dist[i * n + j], j));
        *row = v;
    }
    let max_row = (0..n)
        .map(|i| (0..n).map(|j| req.dist[i * n + j]).max().unwrap_or(0))
        .max()
        .unwrap_or(0);
    let symmetric = (0..n).all(|i| (0..i).all(|j| req.dist[i * n + j] == req.dist[j * n + i]));
    let inst = Inst {
        n,
        tw,
        symmetric,
        d: req.dist,
        q: req.demand,
        cap: req.capacity,
        a,
        b,
        s,
        near,
        penalty: 2 * max_row.max(1) * n as i64,
        fleet: req.max_vehicles,
    };
    for v in 1..n {
        if Route::new(&inst, vec![v]).is_none() {
            return Err(format!("customer {v} cannot be served by any vehicle"));
        }
    }
    // initial solution: given routes or full recreate
    let mut sol = Sol {
        routes: vec![],
        of: vec![usize::MAX; n],
    };
    let mut seen = vec![false; n];
    for c in &req.routes {
        for &v in c {
            if v == 0 || v >= n || seen[v] {
                return Err("initial routes repeat or reference an invalid customer".into());
            }
            seen[v] = true;
        }
        if !c.is_empty() {
            sol.routes
                .push(Route::new(&inst, c.clone()).ok_or("initial route violates a rule")?);
        }
    }
    sol.compact();
    let mut missing: Vec<usize> = (1..n).filter(|&v| !seen[v]).collect();
    let mut rng = Rng(req.seed ^ 0x9e37_79b9_7f4a_7c15);
    if !missing.is_empty() {
        recreate(&inst, &mut sol, &mut rng, &mut missing);
    }
    let deadline = Instant::now() + Duration::from_millis(req.time_limit_ms);
    let shared = Arc::new(Mutex::new(Shared {
        best: None,
        pool: HashSet::new(),
        pool_out: vec![],
        iterations: 0,
        accepted: 0,
    }));
    let limit = req.pool_limit;
    let inst = Arc::new(inst);
    let start_sol = sol.clone();
    std::thread::scope(|scope| {
        for w in 0..req.workers {
            let inst = Arc::clone(&inst);
            let shared = Arc::clone(&shared);
            let start = start_sol.clone();
            let seed = req
                .seed
                .wrapping_add(0x5851_f42d_4c95_7f2d_u64.wrapping_mul(w as u64 + 1));
            let (t0, t1, fleet) = (req.temperature_start, req.temperature_end, req.max_vehicles);
            scope.spawn(move || {
                worker(
                    &inst,
                    start,
                    WorkerConfig {
                        fleet,
                        seed,
                        deadline,
                        t0,
                        t1,
                        limit,
                    },
                    &shared,
                )
            });
        }
    });
    let g = shared.lock().unwrap();
    let (_, best) = g
        .best
        .clone()
        .unwrap_or((sol.cost(&inst, req.max_vehicles), sol));
    Ok(Response {
        schema_version: 1,
        routes: best.routes.iter().map(|r| r.c.clone()).collect(),
        distance: best.distance(),
        excess_vehicles: best.used().saturating_sub(req.max_vehicles),
        iterations: g.iterations,
        accepted: g.accepted,
        pool: g.pool_out.clone(),
        workers: req.workers,
        proof_scope: "none",
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn grid(n: usize, tw: bool) -> Request {
        let pts: Vec<(i64, i64)> = (0..n)
            .map(|i| (((i * 37) % 23) as i64 * 10, ((i * 11) % 17) as i64 * 10))
            .collect();
        let dist = (0..n * n)
            .map(|k| {
                let (i, j) = (k / n, k % n);
                (((pts[i].0 - pts[j].0).pow(2) + (pts[i].1 - pts[j].1).pow(2)) as f64)
                    .sqrt()
                    .floor() as i64
            })
            .collect();
        Request {
            schema_version: 1,
            n,
            dist,
            demand: (0..n)
                .map(|i| if i == 0 { 0 } else { 1 + (i as i64 % 4) })
                .collect(),
            capacity: 15,
            ready: if tw {
                (0..n)
                    .map(|i| if i == 0 { 0 } else { (i as i64 % 5) * 100 })
                    .collect()
            } else {
                vec![]
            },
            due: if tw {
                (0..n)
                    .map(|i| {
                        if i == 0 {
                            100_000
                        } else {
                            (i as i64 % 5) * 100 + 600
                        }
                    })
                    .collect()
            } else {
                vec![]
            },
            service: if tw {
                (0..n).map(|i| if i == 0 { 0 } else { 10 }).collect()
            } else {
                vec![]
            },
            max_vehicles: n,
            routes: vec![],
            seed: 7,
            workers: 2,
            time_limit_ms: 200,
            temperature_start: 10.0,
            temperature_end: 0.1,
            pool_limit: 1000,
        }
    }

    fn check(req: &Request, routes: &[Vec<usize>]) -> i64 {
        let n = req.n;
        let mut seen = vec![false; n];
        let mut total = 0;
        for r in routes {
            let mut load = 0;
            let mut prev = 0;
            let mut t = if req.ready.is_empty() {
                0
            } else {
                req.ready[0]
            };
            for &v in r {
                assert!(!seen[v]);
                seen[v] = true;
                load += req.demand[v];
                total += req.dist[prev * n + v];
                if !req.ready.is_empty() {
                    t = (t + req.service[prev] + req.dist[prev * n + v]).max(req.ready[v]);
                    assert!(t <= req.due[v]);
                }
                prev = v;
            }
            total += req.dist[prev * n];
            assert!(load <= req.capacity);
        }
        assert!(seen[1..].iter().all(|&x| x));
        total
    }

    #[test]
    fn solutions_and_pool_are_feasible_and_scored_exactly() {
        for tw in [false, true] {
            let req = grid(40, tw);
            let copy = grid(40, tw);
            let r = solve(req).unwrap();
            assert_eq!(check(&copy, &r.routes), r.distance);
            for (route, cost) in &r.pool {
                let mut prev = 0;
                let mut c = 0;
                for &v in route {
                    c += copy.dist[prev * copy.n + v];
                    prev = v;
                }
                c += copy.dist[prev * copy.n];
                assert_eq!(c, *cost);
            }
        }
    }

    #[test]
    fn insertion_delta_matches_recomputation() {
        let req = grid(30, true);
        let n = req.n;
        let inst = Inst {
            n,
            d: req.dist.clone(),
            q: req.demand.clone(),
            cap: req.capacity,
            a: req.ready.clone(),
            b: req.due.clone(),
            s: req.service.clone(),
            near: vec![vec![]; n],
            penalty: 1,
            fleet: n,
            tw: true,
            symmetric: true,
        };
        let r = Route::new(&inst, vec![1, 6, 11]).unwrap();
        for v in [2usize, 3, 4, 5, 7] {
            for k in 0..=r.c.len() {
                let mut c = r.c.clone();
                c.insert(k, v);
                let full = Route::new(&inst, c);
                match (r.insertion(&inst, v, k), full) {
                    (Some(delta), Some(f)) => assert_eq!(r.dist + delta, f.dist),
                    (None, Some(f)) => assert!(
                        f.load > inst.cap || r.load + inst.q[v] > inst.cap,
                        "missed feasible insertion"
                    ),
                    (Some(_), None) => {
                        let mut c2 = r.c.clone();
                        c2.insert(k, v);
                        let load: i64 = c2.iter().map(|&x| inst.q[x]).sum();
                        assert!(load > inst.cap, "accepted infeasible insertion");
                    }
                    (None, None) => {}
                }
            }
        }
    }
    #[test]
    fn reusable_candidate_buffers_match_clone_reference_after_acceptance_and_rejection() {
        let r = grid(30, false);
        let n = r.n;
        let inst = Inst {
            n,
            d: r.dist,
            q: r.demand,
            cap: r.capacity,
            a: vec![0; n],
            b: vec![INF; n],
            s: vec![0; n],
            near: (0..n)
                .map(|i| {
                    let mut v: Vec<usize> = (1..n).collect();
                    v.sort_by_key(|&j| (r.seed.wrapping_add((i + j) as u64), j));
                    v
                })
                .collect(),
            penalty: 1_000_000,
            fleet: n,
            tw: false,
            symmetric: true,
        };
        let mut source = Sol {
            routes: vec![],
            of: vec![usize::MAX; n],
        };
        let mut seed = Rng(1);
        let mut missing: Vec<usize> = (1..n).collect();
        recreate(&inst, &mut source, &mut seed, &mut missing);
        let mut reference = source.clone();
        let mut scratch = source.clone();
        let (mut a, mut b) = (Rng(7), Rng(7));
        for step in 0..120 {
            let mut expected = reference.clone();
            scratch.reuse_from(&source);
            let (mut left, mut right) = (vec![], vec![]);
            ruin(&inst, &mut expected, &mut a, &mut left);
            recreate(&inst, &mut expected, &mut a, &mut left);
            ruin(&inst, &mut scratch, &mut b, &mut right);
            recreate(&inst, &mut scratch, &mut b, &mut right);
            assert_eq!(scratch, expected);
            assert_eq!(a.0, b.0);
            if step % 3 != 0 {
                reference = expected;
                std::mem::swap(&mut source, &mut scratch);
            }
            assert_eq!(source, reference);
        }
    }
}
