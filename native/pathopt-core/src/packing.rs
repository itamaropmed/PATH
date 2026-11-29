//! Independently implemented feasible ejection-chain packing search.
//! Integer loads and explicit rollback protect coverage/capacity/conflict invariants.
use serde::{Deserialize, Serialize};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PackingRequest {
    pub schema_version: u32,
    pub sizes: Vec<Vec<i64>>,
    pub capacities: Vec<i64>,
    pub conflicts: Vec<[usize; 2]>,
    pub bins: Vec<Vec<usize>>,
    pub seed: u64,
    pub workers: usize,
    pub time_limit_ms: u64,
}
#[derive(Clone, Serialize)]
pub struct PackingImprovement {
    pub elapsed_ms: u128,
    pub objective: usize,
    pub bins: Vec<Vec<usize>>,
}
#[derive(Serialize)]
pub struct PackingResponse {
    pub schema_version: u32,
    pub improvements: Vec<PackingImprovement>,
    pub iterations: u64,
    pub successful_chains: u64,
    pub workers: usize,
    pub lower_bound: usize,
    pub proof_scope: &'static str,
}
struct Data {
    sizes: Vec<Vec<i64>>,
    capacities: Vec<i64>,
    adjacency: Vec<Vec<usize>>,
    weight: Vec<f64>,
    lower: usize,
}
#[derive(Clone)]
struct State {
    bins: Vec<Vec<usize>>,
    position: Vec<usize>,
    owner: Vec<usize>,
    loads: Vec<Vec<i64>>,
}
struct Rng(u64);
impl Rng {
    fn new(seed: u64) -> Self {
        Self(seed.wrapping_add(0x9e3779b97f4a7c15).max(1))
    }
    fn next(&mut self, n: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 as usize) % n
    }
}
impl State {
    fn new(data: &Data, bins: Vec<Vec<usize>>) -> Result<Self, String> {
        let n = data.sizes.len();
        let bins: Vec<_> = bins.into_iter().filter(|b| !b.is_empty()).collect();
        let mut state = Self {
            position: vec![0; n],
            owner: vec![usize::MAX; n],
            loads: vec![vec![0; data.capacities.len()]; bins.len()],
            bins,
        };
        for (k, items) in state.bins.iter().enumerate() {
            for (p, &item) in items.iter().enumerate() {
                if item >= n || state.owner[item] != usize::MAX {
                    return Err("duplicate or invalid item".into());
                }
                state.owner[item] = k;
                state.position[item] = p;
                for (d, &size) in data.sizes[item].iter().enumerate() {
                    state.loads[k][d] += size;
                }
            }
            if state.loads[k]
                .iter()
                .zip(&data.capacities)
                .any(|(v, c)| v > c)
            {
                return Err("infeasible bin".into());
            }
        }
        if state.owner.contains(&usize::MAX) {
            return Err("missing item".into());
        }
        for (i, neighbours) in data.adjacency.iter().enumerate() {
            if neighbours.iter().any(|&j| state.owner[i] == state.owner[j]) {
                return Err("conflicting items".into());
            }
        }
        Ok(state)
    }
    fn remove(&mut self, data: &Data, item: usize) {
        let k = self.owner[item];
        let p = self.position[item];
        self.bins[k].swap_remove(p);
        if p < self.bins[k].len() {
            self.position[self.bins[k][p]] = p;
        }
        self.owner[item] = usize::MAX;
        for (d, &size) in data.sizes[item].iter().enumerate() {
            self.loads[k][d] -= size;
        }
    }
    fn insert(&mut self, data: &Data, item: usize, bin: usize) {
        self.position[item] = self.bins[bin].len();
        self.owner[item] = bin;
        self.bins[bin].push(item);
        for (d, &size) in data.sizes[item].iter().enumerate() {
            self.loads[bin][d] += size;
        }
    }
    fn fits(&self, data: &Data, item: usize, bin: usize, replaced: Option<usize>) -> bool {
        if data.capacities.iter().enumerate().any(|(d, &cap)| {
            self.loads[bin][d] + data.sizes[item][d] - replaced.map_or(0, |j| data.sizes[j][d])
                > cap
        }) {
            return false;
        }
        !data.adjacency[item]
            .iter()
            .any(|&j| self.owner[j] == bin && Some(j) != replaced)
    }
    fn snapshot(&self) -> Vec<Vec<usize>> {
        let mut bins: Vec<_> = self
            .bins
            .iter()
            .filter(|b| !b.is_empty())
            .cloned()
            .collect();
        for bin in &mut bins {
            bin.sort_unstable();
        }
        bins.sort_unstable_by_key(|bin| bin[0]);
        bins
    }
    fn count(&self) -> usize {
        self.bins.iter().filter(|b| !b.is_empty()).count()
    }
    fn chain(&mut self, data: &Data, rng: &mut Rng, deadline: Instant) -> bool {
        let active: Vec<_> = (0..self.bins.len())
            .filter(|&k| !self.bins[k].is_empty())
            .collect();
        if active.len() <= 1 {
            return false;
        }
        let mut source = active[rng.next(active.len())];
        if rng.next(5) != 0 {
            let score = |k: usize| {
                self.loads[k]
                    .iter()
                    .zip(&data.capacities)
                    .map(|(&v, &c)| v as f64 / c as f64)
                    .sum::<f64>()
            };
            for _ in 0..32 {
                let k = active[rng.next(active.len())];
                if score(k) < score(source) {
                    source = k;
                }
            }
        }
        let mut pending = self.bins[source][rng.next(self.bins[source].len())];
        let mut undo = vec![(pending, source)];
        self.remove(data, pending);
        let offset = rng.next(active.len());
        let mut success = false;
        while Instant::now() < deadline {
            let mut eject = None;
            let mut direct = None;
            for index in 0..active.len() {
                if index % 32 == 0 && Instant::now() >= deadline {
                    break;
                }
                let k = active[(offset + index) % active.len()];
                if k == source || self.bins[k].is_empty() {
                    continue;
                }
                if self.fits(data, pending, k, None) {
                    direct = Some(k);
                    break;
                }
                for &j in &self.bins[k] {
                    if data.weight[j] + 1e-12 < data.weight[pending]
                        && eject.is_none_or(|(best, _)| data.weight[j] < data.weight[best])
                        && self.fits(data, pending, k, Some(j))
                    {
                        eject = Some((j, k));
                    }
                }
            }
            if let Some(k) = direct {
                self.insert(data, pending, k);
                success = true;
                break;
            }
            let Some((item, k)) = eject else {
                break;
            };
            if Instant::now() >= deadline {
                break;
            }
            undo.push((item, k));
            self.remove(data, item);
            self.insert(data, pending, k);
            pending = item;
        }
        if !success {
            for &(item, _) in &undo {
                if self.owner[item] != usize::MAX {
                    self.remove(data, item);
                }
            }
            for &(item, bin) in &undo {
                self.insert(data, item, bin);
            }
        }
        success
    }
}
fn prepare(request: &PackingRequest) -> Result<Data, String> {
    let n = request.sizes.len();
    let dims = request.capacities.len();
    if request.schema_version != 1
        || n == 0
        || n > 100_000
        || dims == 0
        || dims > 128
        || n.checked_mul(dims).is_none_or(|v| v > 20_000_000)
        || request
            .capacities
            .iter()
            .any(|&c| c <= 0 || c > 1_000_000_000_000)
        || request.sizes.iter().any(|row| {
            row.len() != dims
                || row
                    .iter()
                    .zip(&request.capacities)
                    .any(|(&v, &c)| v < 0 || v > c)
        })
        || request.workers == 0
        || request.workers > 256
        || request.time_limit_ms > 86_400_000
    {
        return Err("unsupported dimensions, limits or sizes".into());
    }
    let mut lower = 1;
    for (d, &cap) in request.capacities.iter().enumerate() {
        let total: i128 = request.sizes.iter().map(|row| row[d] as i128).sum();
        if total > 1_i128 << 60 {
            return Err("resource arithmetic limit".into());
        }
        lower = lower.max(((total + cap as i128 - 1) / cap as i128) as usize);
        lower = lower.max(request.sizes.iter().filter(|row| row[d] > cap / 2).count());
    }
    let mut adjacency = vec![vec![]; n];
    for &[a, b] in &request.conflicts {
        if a >= n || b >= n || a == b {
            return Err("invalid conflict".into());
        }
        adjacency[a].push(b);
        adjacency[b].push(a);
    }
    let weight = request
        .sizes
        .iter()
        .map(|row| {
            row.iter()
                .zip(&request.capacities)
                .map(|(&v, &c)| v as f64 / c as f64)
                .sum()
        })
        .collect();
    Ok(Data {
        sizes: request.sizes.clone(),
        capacities: request.capacities.clone(),
        adjacency,
        weight,
        lower,
    })
}
pub fn solve_packing(request: PackingRequest) -> Result<PackingResponse, String> {
    let started = Instant::now();
    let data = Arc::new(prepare(&request)?);
    let initial = State::new(&data, request.bins.clone())?.snapshot();
    let working_cells = initial
        .len()
        .checked_mul(data.capacities.len())
        .and_then(|v| v.checked_add(data.sizes.len().saturating_mul(3)))
        .and_then(|v| v.checked_mul(request.workers));
    if working_cells.is_none_or(|v| v > 50_000_000) {
        return Err("parallel working-memory limit exceeded; reduce workers".into());
    }
    let best_count = AtomicUsize::new(initial.len());
    let best = Mutex::new(initial.clone());
    let improvements = Mutex::new(vec![PackingImprovement {
        elapsed_ms: started.elapsed().as_millis(),
        objective: initial.len(),
        bins: initial,
    }]);
    let iterations = AtomicU64::new(0);
    let successes = AtomicU64::new(0);
    let deadline = started + Duration::from_millis(request.time_limit_ms);
    std::thread::scope(|scope| {
        for worker in 0..request.workers {
            let data = &data;
            let best = &best;
            let best_count = &best_count;
            let improvements = &improvements;
            let iterations = &iterations;
            let successes = &successes;
            let seed = request.seed.wrapping_add(worker as u64 * 0x100000001b3);
            scope.spawn(move || {
                let mut rng = Rng::new(seed);
                let mut state = State::new(data, best.lock().unwrap().clone()).unwrap();
                let mut steps = 0;
                while Instant::now() < deadline && best_count.load(Ordering::Relaxed) > data.lower {
                    if state.count() > best_count.load(Ordering::Relaxed) {
                        state = State::new(data, best.lock().unwrap().clone()).unwrap();
                    }
                    if state.chain(data, &mut rng, deadline) {
                        successes.fetch_add(1, Ordering::Relaxed);
                    }
                    iterations.fetch_add(1, Ordering::Relaxed);
                    steps += 1;
                    let count = state.count();
                    if count < best_count.load(Ordering::Relaxed) {
                        let mut incumbent = best.lock().unwrap();
                        if count < incumbent.len() {
                            *incumbent = state.snapshot();
                            best_count.store(count, Ordering::Relaxed);
                            let mut log = improvements.lock().unwrap();
                            if log.len() >= 16 {
                                log.remove(1);
                            }
                            log.push(PackingImprovement {
                                elapsed_ms: started.elapsed().as_millis(),
                                objective: count,
                                bins: incumbent.clone(),
                            });
                        }
                    }
                    if steps % 2000 == 0 {
                        state = State::new(data, best.lock().unwrap().clone()).unwrap();
                    }
                }
            });
        }
    });
    let response = PackingResponse {
        schema_version: 1,
        improvements: improvements.into_inner().unwrap(),
        iterations: iterations.load(Ordering::Relaxed),
        successful_chains: successes.load(Ordering::Relaxed),
        workers: request.workers,
        lower_bound: data.lower,
        proof_scope: "none",
    };
    // Independent full validation of every externally visible state.
    for event in &response.improvements {
        State::new(&data, event.bins.clone())?;
    }
    Ok(response)
}
#[cfg(test)]
mod tests {
    use super::*;
    fn request() -> PackingRequest {
        PackingRequest {
            schema_version: 1,
            sizes: vec![vec![6], vec![4], vec![5], vec![5]],
            capacities: vec![10],
            conflicts: vec![],
            bins: vec![vec![0], vec![1, 2], vec![3]],
            seed: 42,
            workers: 1,
            time_limit_ms: 100,
        }
    }
    #[test]
    fn chain_eliminates_bin_and_preserves_coverage() {
        let response = solve_packing(request()).unwrap();
        assert_eq!(response.improvements.last().unwrap().objective, 2);
        assert_eq!(response.lower_bound, 2);
    }
    #[test]
    fn invalid_and_missing_items_fail() {
        let mut r = request();
        r.bins = vec![vec![0, 1], vec![2]];
        assert!(solve_packing(r).is_err());
        let mut r = request();
        r.bins = vec![vec![0, 1, 2], vec![3]];
        assert!(solve_packing(r).is_err());
    }
    #[test]
    fn failed_chain_rolls_back_exact_decisions() {
        let mut r = request();
        r.conflicts = vec![[0, 1], [0, 2], [0, 3], [1, 3], [2, 3]];
        r.bins = vec![vec![0], vec![1, 2], vec![3]];
        let data = prepare(&r).unwrap();
        let mut state = State::new(&data, r.bins).unwrap();
        let before = state.snapshot();
        let mut rng = Rng::new(10);
        for _ in 0..100 {
            state.chain(&data, &mut rng, Instant::now() + Duration::from_secs(1));
            assert_eq!(state.snapshot(), before);
        }
    }
    #[test]
    fn zero_budget_keeps_valid_warm_start_and_limits_are_checked() {
        let mut r = request();
        r.time_limit_ms = 0;
        let s = solve_packing(r).unwrap();
        assert_eq!(s.improvements.last().unwrap().objective, 3);
        let mut r = request();
        r.workers = 0;
        assert!(solve_packing(r).is_err());
    }
}
