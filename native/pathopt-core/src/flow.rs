//! Independent permutation flow-shop iterated greedy search with accelerated insertion.
use serde::{Deserialize, Serialize};
use std::sync::{
    Arc, Mutex,
    atomic::{AtomicU64, Ordering},
};
use std::time::{Duration, Instant};

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FlowRequest {
    pub schema_version: u32,
    pub times: Vec<Vec<u64>>,
    pub order: Vec<usize>,
    pub seed: u64,
    pub workers: usize,
    pub time_limit_ms: u64,
}
#[derive(Clone, Serialize)]
pub struct Improvement {
    pub elapsed_ms: u128,
    pub objective: u64,
    pub order: Vec<usize>,
}
#[derive(Serialize)]
pub struct FlowResponse {
    pub schema_version: u32,
    pub improvements: Vec<Improvement>,
    pub iterations: u64,
    pub workers: usize,
    pub lower_bound: u64,
    pub proof_scope: &'static str,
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
    fn real(&mut self) -> f64 {
        self.next(1_000_000) as f64 / 1_000_000.0
    }
    fn shuffle(&mut self, v: &mut [usize]) {
        for i in (1..v.len()).rev() {
            let j = self.next(i + 1);
            v.swap(i, j);
        }
    }
}
pub fn completion(times: &[Vec<u64>], order: &[usize]) -> u64 {
    let mut ends = vec![0; times[0].len()];
    for &j in order {
        let mut previous = 0;
        for (k, &d) in times[j].iter().enumerate() {
            ends[k] = ends[k].max(previous) + d;
            previous = ends[k];
        }
    }
    *ends.last().unwrap()
}
fn permutation(order: &[usize], n: usize) -> bool {
    if order.len() != n {
        return false;
    }
    let mut seen = vec![false; n];
    for &j in order {
        if j >= n || seen[j] {
            return false;
        }
        seen[j] = true;
    }
    true
}
fn insert(
    times: &[Vec<u64>],
    partial: &[usize],
    job: usize,
    deadline: Instant,
) -> Option<(Vec<usize>, u64)> {
    let n = partial.len();
    let m = times[0].len();
    if Instant::now() >= deadline {
        return None;
    }
    let mut head = vec![0u64; (n + 1) * m];
    let mut tail = vec![0u64; (n + 1) * (m + 1)];
    for (i, &j) in partial.iter().enumerate() {
        if Instant::now() >= deadline {
            return None;
        }
        for k in 0..m {
            head[(i + 1) * m + k] =
                head[i * m + k].max(if k == 0 { 0 } else { head[(i + 1) * m + k - 1] })
                    + times[j][k];
        }
    }
    for i in (0..n).rev() {
        if Instant::now() >= deadline {
            return None;
        }
        for k in (0..m).rev() {
            tail[i * (m + 1) + k] =
                tail[(i + 1) * (m + 1) + k].max(tail[i * (m + 1) + k + 1]) + times[partial[i]][k];
        }
    }
    let (mut best, mut position) = (u64::MAX, 0);
    for i in 0..=n {
        if Instant::now() >= deadline {
            return None;
        }
        let (mut end, mut value) = (0u64, 0u64);
        for k in 0..m {
            end = head[i * m + k].max(end) + times[job][k];
            value = value.max(end + tail[i * (m + 1) + k]);
        }
        if value < best {
            best = value;
            position = i;
        }
    }
    let mut result = partial.to_vec();
    result.insert(position, job);
    Some((result, best))
}
fn descent(
    times: &[Vec<u64>],
    order: &mut Vec<usize>,
    rng: &mut Rng,
    deadline: Instant,
    passes: usize,
) {
    let mut score = completion(times, order);
    for _ in 0..passes {
        let mut changed = false;
        let mut jobs = order.clone();
        rng.shuffle(&mut jobs);
        for j in jobs {
            if Instant::now() >= deadline {
                return;
            }
            let mut partial = order.clone();
            partial.remove(partial.iter().position(|&x| x == j).unwrap());
            let Some((trial, value)) = insert(times, &partial, j, deadline) else {
                return;
            };
            if value < score {
                *order = trial;
                score = value;
                changed = true;
            }
        }
        if !changed {
            break;
        }
    }
}
pub fn solve_flow(r: FlowRequest) -> Result<FlowResponse, String> {
    let started = Instant::now();
    let n = r.times.len();
    let m = r.times.first().map_or(0, Vec::len);
    let sum = r
        .times
        .iter()
        .flatten()
        .try_fold(0u64, |a, &b| a.checked_add(b))
        .ok_or("duration overflow")?;
    if r.schema_version != 1
        || n == 0
        || n > 5000
        || m == 0
        || m > 128
        || r.workers == 0
        || r.workers > 256
        || r.time_limit_ms > 86_400_000
        || r.times.iter().any(|row| row.len() != m)
        || sum > 1_000_000_000_000
        || n.checked_mul(m)
            .and_then(|v| v.checked_mul(r.workers))
            .is_none_or(|v| v > 4_000_000)
        || !permutation(&r.order, n)
    {
        return Err("invalid flow-shop dimensions, permutation or limits".into());
    }
    let deadline = started + Duration::from_millis(r.time_limit_ms);
    let mut lower: u64 = r
        .times
        .iter()
        .map(|row| row.iter().sum::<u64>())
        .max()
        .unwrap();
    for k in 0..m {
        let work: u64 = r.times.iter().map(|row| row[k]).sum();
        let prefix = r
            .times
            .iter()
            .map(|row| row[..k].iter().sum::<u64>())
            .min()
            .unwrap();
        let suffix = r
            .times
            .iter()
            .map(|row| row[k + 1..].iter().sum::<u64>())
            .min()
            .unwrap();
        lower = lower.max(work + prefix + suffix);
    }
    let initial = completion(&r.times, &r.order);
    let best = Arc::new(Mutex::new(vec![Improvement {
        elapsed_ms: 0,
        objective: initial,
        order: r.order.clone(),
    }]));
    let iterations = Arc::new(AtomicU64::new(0));
    let times = Arc::new(r.times);
    let mut handles = vec![];
    for worker in 0..r.workers {
        let times = times.clone();
        let best = best.clone();
        let iterations = iterations.clone();
        let warm = r.order.clone();
        let seed = r.seed.wrapping_add((worker as u64).wrapping_mul(104729));
        handles.push(std::thread::spawn(move || {
            let mut rng = Rng::new(seed);
            let mut order = warm;
            let publish = |candidate: &[usize]| {
                let value = completion(&times, candidate);
                let mut history = best.lock().unwrap();
                if value < history.last().unwrap().objective {
                    history.push(Improvement {
                        elapsed_ms: started.elapsed().as_millis(),
                        objective: value,
                        order: candidate.to_vec(),
                    });
                    if history.len() > 8 {
                        history.remove(1);
                    }
                }
            };
            // Independent constructive starts; keep the validated warm solution if initialization times out.
            let mut jobs: Vec<_> = (0..n).collect();
            rng.shuffle(&mut jobs);
            if worker % 3 != 2 {
                jobs.sort_by_key(|&j| std::cmp::Reverse(times[j].iter().sum::<u64>()));
            }
            let mut constructed = vec![];
            for j in jobs {
                if let Some((next, _)) = insert(&times, &constructed, j, deadline) {
                    constructed = next;
                } else {
                    break;
                }
            }
            if constructed.len() == n {
                order = constructed;
                descent(&times, &mut order, &mut rng, deadline, 2);
                publish(&order);
            }
            let mean = sum as f64 / (n * m) as f64;
            let temperature = mean * [0.0, 0.02, 0.04, 0.08, 0.16][worker % 5];
            let mut score = completion(&times, &order);
            let mut round = 0usize;
            while Instant::now() < deadline {
                if best.lock().unwrap().last().unwrap().objective <= lower {
                    break;
                }
                let mut partial = order.clone();
                let count = [2, 3, 4, 6, 8][worker % 5].min(n);
                let mut removed = vec![];
                for _ in 0..count {
                    let position = rng.next(partial.len());
                    removed.push(partial.remove(position));
                }
                if round.is_multiple_of(3) && !partial.is_empty() {
                    descent(&times, &mut partial, &mut rng, deadline, 1);
                }
                let mut complete = true;
                for j in removed {
                    if let Some((next, _)) = insert(&times, &partial, j, deadline) {
                        partial = next;
                    } else {
                        complete = false;
                        break;
                    }
                }
                if !complete {
                    break;
                }
                descent(&times, &mut partial, &mut rng, deadline, 2);
                let value = completion(&times, &partial);
                publish(&partial);
                if value <= score
                    || temperature > 0.0
                        && rng.real() < ((score as f64 - value as f64) / temperature).exp()
                {
                    order = partial;
                    score = value;
                }
                round += 1;
                iterations.fetch_add(1, Ordering::Relaxed);
                if round.is_multiple_of(64) {
                    let shared = best.lock().unwrap().last().unwrap().clone();
                    if shared.objective < score {
                        order = shared.order;
                        score = shared.objective;
                    }
                }
            }
        }));
    }
    for h in handles {
        h.join().map_err(|_| "flow worker failed")?;
    }
    let history = best.lock().map_err(|_| "flow result lock failed")?.clone();
    Ok(FlowResponse {
        schema_version: 1,
        improvements: history,
        iterations: iterations.load(Ordering::Relaxed),
        workers: r.workers,
        lower_bound: lower,
        proof_scope: "none",
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn insertion_matches_every_direct_position() {
        let mut rng = Rng::new(71);
        for n in 1..9 {
            for m in 1..6 {
                let times: Vec<Vec<_>> = (0..n)
                    .map(|_| (0..m).map(|_| rng.next(10) as u64).collect())
                    .collect();
                let mut partial: Vec<_> = (0..n - 1).collect();
                rng.shuffle(&mut partial);
                let (order, score) = insert(
                    &times,
                    &partial,
                    n - 1,
                    Instant::now() + Duration::from_secs(1),
                )
                .unwrap();
                let expected = (0..n)
                    .map(|i| {
                        let mut trial = partial.clone();
                        trial.insert(i, n - 1);
                        completion(&times, &trial)
                    })
                    .min()
                    .unwrap();
                assert_eq!(score, expected);
                assert_eq!(completion(&times, &order), score);
                assert!(permutation(&order, n));
            }
        }
    }
    fn request() -> FlowRequest {
        FlowRequest {
            schema_version: 1,
            times: vec![vec![2, 1], vec![1, 2]],
            order: vec![0, 1],
            seed: 0,
            workers: 2,
            time_limit_ms: 1000,
        }
    }
    #[test]
    fn validates_and_improves_warm_solution() {
        let result = solve_flow(request()).unwrap();
        let mut previous = 5;
        for event in result.improvements {
            assert!(permutation(&event.order, 2));
            assert_eq!(event.objective, completion(&request().times, &event.order));
            assert!(event.objective <= previous);
            previous = event.objective;
        }
        assert_eq!(previous, 4);
        assert_eq!(result.proof_scope, "none");
    }
    #[test]
    fn malformed_inputs_fail_without_indexing_panics() {
        let mut r = request();
        r.order = vec![0, 0];
        assert!(solve_flow(r).is_err());
        let mut r = request();
        r.times[1].clear();
        assert!(solve_flow(r).is_err());
        let mut r = request();
        r.workers = 0;
        assert!(solve_flow(r).is_err());
    }
    #[test]
    fn zero_budget_preserves_seed_and_zero_times() {
        let mut r = request();
        r.time_limit_ms = 0;
        r.times = vec![vec![0, 0], vec![0, 0]];
        let result = solve_flow(r).unwrap();
        assert_eq!(result.improvements[0].objective, 0);
    }
}
