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
// At most 32 rows x 128 machines of recurrence work between clock polls.
const DEADLINE_POLL_ROWS: usize = 32;

#[derive(Default)]
struct InsertionWorkspace {
    head: Vec<u64>,
    tail: Vec<u64>,
}
impl InsertionWorkspace {
    fn with_capacity(jobs: usize, machines: usize) -> Self {
        Self {
            head: Vec::with_capacity((jobs + 1) * machines),
            tail: Vec::with_capacity((jobs + 1) * (machines + 1)),
        }
    }

    fn best_insert(
        &mut self,
        times: &[Vec<u64>],
        partial: &[usize],
        job: usize,
        deadline: Instant,
    ) -> Option<(usize, u64)> {
        let n = partial.len();
        let m = times[0].len();
        if Instant::now() >= deadline {
            return None;
        }
        self.head.resize((n + 1) * m, 0);
        self.tail.resize((n + 1) * (m + 1), 0);
        let head = &mut self.head;
        let tail = &mut self.tail;
        // Interior cells are overwritten by the recurrence. Reset all boundary cells,
        // including when the partial permutation shrinks or the machine count changes.
        head[..m].fill(0);
        tail[n * (m + 1)..(n + 1) * (m + 1)].fill(0);
        for i in 0..n {
            tail[i * (m + 1) + m] = 0;
        }
        for (i, &j) in partial.iter().enumerate() {
            if i.is_multiple_of(DEADLINE_POLL_ROWS) && Instant::now() >= deadline {
                return None;
            }
            for k in 0..m {
                head[(i + 1) * m + k] =
                    head[i * m + k].max(if k == 0 { 0 } else { head[(i + 1) * m + k - 1] })
                        + times[j][k];
            }
        }
        for i in (0..n).rev() {
            if i.is_multiple_of(DEADLINE_POLL_ROWS) && Instant::now() >= deadline {
                return None;
            }
            for k in (0..m).rev() {
                tail[i * (m + 1) + k] = tail[(i + 1) * (m + 1) + k].max(tail[i * (m + 1) + k + 1])
                    + times[partial[i]][k];
            }
        }
        let (mut best, mut position) = (u64::MAX, 0);
        for i in 0..=n {
            if i.is_multiple_of(DEADLINE_POLL_ROWS) && Instant::now() >= deadline {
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
        Some((position, best))
    }
}
fn descent(
    times: &[Vec<u64>],
    order: &mut Vec<usize>,
    rng: &mut Rng,
    deadline: Instant,
    passes: usize,
    workspace: &mut InsertionWorkspace,
) {
    let mut score = completion(times, order);
    let mut jobs = Vec::with_capacity(order.len());
    let mut partial = Vec::with_capacity(order.len());
    for _ in 0..passes {
        let mut changed = false;
        jobs.clear();
        jobs.extend_from_slice(order);
        rng.shuffle(&mut jobs);
        for &j in &jobs {
            if Instant::now() >= deadline {
                return;
            }
            partial.clear();
            partial.extend_from_slice(order);
            partial.remove(partial.iter().position(|&x| x == j).unwrap());
            let Some((position, value)) = workspace.best_insert(times, &partial, j, deadline)
            else {
                return;
            };
            if value < score {
                partial.insert(position, j);
                std::mem::swap(order, &mut partial);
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
            let mut workspace = InsertionWorkspace::with_capacity(n, m);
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
            let mut constructed = Vec::with_capacity(n);
            for j in jobs {
                if let Some((position, _)) =
                    workspace.best_insert(&times, &constructed, j, deadline)
                {
                    constructed.insert(position, j);
                } else {
                    break;
                }
            }
            if constructed.len() == n {
                order = constructed;
                descent(&times, &mut order, &mut rng, deadline, 2, &mut workspace);
                publish(&order);
            }
            let mean = sum as f64 / (n * m) as f64;
            let temperature = mean * [0.0, 0.02, 0.04, 0.08, 0.16][worker % 5];
            let mut score = completion(&times, &order);
            let mut round = 0usize;
            let mut partial = Vec::with_capacity(n);
            let mut removed = Vec::with_capacity(8);
            while Instant::now() < deadline {
                if best.lock().unwrap().last().unwrap().objective <= lower {
                    break;
                }
                partial.clear();
                partial.extend_from_slice(&order);
                let count = [2, 3, 4, 6, 8][worker % 5].min(n);
                removed.clear();
                for _ in 0..count {
                    let position = rng.next(partial.len());
                    removed.push(partial.remove(position));
                }
                if round.is_multiple_of(3) && !partial.is_empty() {
                    descent(&times, &mut partial, &mut rng, deadline, 1, &mut workspace);
                }
                let mut complete = true;
                for &j in &removed {
                    if let Some((position, _)) =
                        workspace.best_insert(&times, &partial, j, deadline)
                    {
                        partial.insert(position, j);
                    } else {
                        complete = false;
                        break;
                    }
                }
                if !complete {
                    break;
                }
                descent(&times, &mut partial, &mut rng, deadline, 2, &mut workspace);
                let value = completion(&times, &partial);
                publish(&partial);
                if value <= score
                    || temperature > 0.0
                        && rng.real() < ((score as f64 - value as f64) / temperature).exp()
                {
                    std::mem::swap(&mut order, &mut partial);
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
                let (position, score) = InsertionWorkspace::default()
                    .best_insert(
                        &times,
                        &partial,
                        n - 1,
                        Instant::now() + Duration::from_secs(1),
                    )
                    .unwrap();
                let mut order = partial.clone();
                order.insert(position, n - 1);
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
    #[test]
    fn workspace_reuse_matches_bruteforce_across_shape_changes() {
        let mut workspace = InsertionWorkspace::default();
        let mut rng = Rng::new(842);
        let deadline = Instant::now() + Duration::from_secs(3);
        for n in [12, 2, 9, 1, 6, 3, 11] {
            for m in [5, 1, 3, 2, 6] {
                let times: Vec<Vec<_>> = (0..n)
                    .map(|_| (0..m).map(|_| rng.next(11) as u64).collect())
                    .collect();
                let mut partial: Vec<_> = (0..n - 1).collect();
                rng.shuffle(&mut partial);
                let actual = workspace
                    .best_insert(&times, &partial, n - 1, deadline)
                    .unwrap();
                let expected = (0..n)
                    .map(|position| {
                        let mut trial = partial.clone();
                        trial.insert(position, n - 1);
                        (position, completion(&times, &trial))
                    })
                    .min_by_key(|&(_, value)| value)
                    .unwrap();
                assert_eq!(actual, expected);
            }
        }
        assert!(
            workspace
                .best_insert(&[vec![1]], &[], 0, Instant::now())
                .is_none()
        );
    }

    #[test]
    fn workspace_descent_matches_naive_reference_moves() {
        let mut data_rng = Rng::new(519);
        let deadline = Instant::now() + Duration::from_secs(3);
        for n in 1..9 {
            for m in 1..5 {
                let times: Vec<Vec<_>> = (0..n)
                    .map(|_| (0..m).map(|_| data_rng.next(11) as u64).collect())
                    .collect();
                let mut actual: Vec<_> = (0..n).collect();
                data_rng.shuffle(&mut actual);
                let mut expected = actual.clone();
                let (mut rng, mut ref_rng) = (Rng::new(71), Rng::new(71));
                descent(
                    &times,
                    &mut actual,
                    &mut rng,
                    deadline,
                    3,
                    &mut InsertionWorkspace::default(),
                );
                let mut score = completion(&times, &expected);
                for _ in 0..3 {
                    let mut changed = false;
                    let mut jobs = expected.clone();
                    ref_rng.shuffle(&mut jobs);
                    for j in jobs {
                        let mut partial = expected.clone();
                        partial.remove(partial.iter().position(|&v| v == j).unwrap());
                        let (trial, value) = (0..=partial.len())
                            .map(|position| {
                                let mut trial = partial.clone();
                                trial.insert(position, j);
                                let value = completion(&times, &trial);
                                (trial, value)
                            })
                            .min_by_key(|(_, value)| *value)
                            .unwrap();
                        if value < score {
                            expected = trial;
                            score = value;
                            changed = true;
                        }
                    }
                    if !changed {
                        break;
                    }
                }
                assert_eq!(actual, expected);
            }
        }
    }

    #[test]
    #[ignore = "manual release-mode insertion workspace measurement, not a timing assertion"]
    fn profile_insertion_workspace() {
        let mut rng = Rng::new(17);
        let times: Vec<Vec<_>> = (0..200)
            .map(|_| (0..20).map(|_| (rng.next(99) + 1) as u64).collect())
            .collect();
        let partial: Vec<_> = (0..199).collect();
        let deadline = Instant::now() + Duration::from_secs(60);
        let mut measurements = [vec![], vec![]];
        for round in 0..6 {
            for mode in [round % 2, 1 - round % 2] {
                let start = Instant::now();
                let mut workspace = InsertionWorkspace::default();
                let mut checksum = 0u64;
                for _ in 0..4000 {
                    if mode == 0 {
                        workspace = InsertionWorkspace::default();
                    }
                    let (position, score) = workspace
                        .best_insert(
                            std::hint::black_box(&times),
                            std::hint::black_box(&partial),
                            199,
                            deadline,
                        )
                        .unwrap();
                    checksum = checksum.wrapping_add(score + position as u64);
                }
                assert!(checksum > 0);
                std::hint::black_box(checksum);
                measurements[mode].push(start.elapsed().as_secs_f64());
            }
        }
        for values in &mut measurements {
            values.sort_by(f64::total_cmp);
        }
        println!(
            "workspace_profile fresh_s={} reuse_s={} sweeps=4000 shape=200x20 repeats=6",
            measurements[0][3], measurements[1][3]
        );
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
