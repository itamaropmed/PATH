//! Single-mode renewable RCPSP serial generation and forward/backward justification.
//! Candidate schedules are validated independently before publication.
use serde::{Deserialize, Serialize};
use std::cmp::Reverse;
use std::collections::BinaryHeap;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ProjectRequest {
    pub schema_version: u32,
    pub durations: Vec<usize>,
    pub demands: Vec<Vec<i64>>,
    pub capacities: Vec<i64>,
    pub precedence: Vec<[usize; 2]>,
    pub starts: Vec<usize>,
    pub seed: u64,
    pub workers: usize,
    pub time_limit_ms: u64,
    #[serde(default)]
    pub adaptive: bool,
}
#[derive(Clone, Serialize)]
pub struct ProjectImprovement {
    pub elapsed_ms: u128,
    pub objective: usize,
    pub starts: Vec<usize>,
}
#[derive(Serialize)]
pub struct ProjectResponse {
    pub schema_version: u32,
    pub improvements: Vec<ProjectImprovement>,
    pub iterations: u64,
    pub schedules: u64,
    pub workers: usize,
    pub lower_bound: usize,
    pub proof_scope: &'static str,
    pub adaptive: bool,
    pub operator_calls: [u64; 4],
    pub operator_improvements: [u64; 4],
}
struct Data {
    durations: Vec<usize>,
    demands: Vec<Vec<i64>>,
    capacities: Vec<i64>,
    successors: Vec<Vec<usize>>,
    predecessors: Vec<Vec<usize>>,
    horizon: usize,
    lower: usize,
    tails: Vec<usize>,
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
}
fn prepare(r: &ProjectRequest) -> Result<Data, String> {
    let n = r.durations.len();
    let m = r.capacities.len();
    let horizon = r
        .durations
        .iter()
        .try_fold(0usize, |sum, &d| sum.checked_add(d))
        .ok_or("horizon overflow")?;
    if r.schema_version != 1
        || n == 0
        || n > 10000
        || m > 128
        || r.demands.len() != n
        || r.starts.len() != n
        || r.workers == 0
        || r.workers > 256
        || r.time_limit_ms > 86_400_000
        || horizon > 10_000_000
        || m.checked_mul(horizon)
            .and_then(|v| v.checked_mul(r.workers))
            .is_none_or(|v| v > 40_000_000)
        || r.capacities
            .iter()
            .any(|&v| !(0..=1_000_000_000_000).contains(&v))
        || r.demands.iter().any(|row| {
            row.len() != m || row.iter().zip(&r.capacities).any(|(&v, &c)| v < 0 || v > c)
        })
    {
        return Err("unsupported dimensions, resources or limits".into());
    }
    let mut successors = vec![vec![]; n];
    let mut predecessors = vec![vec![]; n];
    let mut edges = r.precedence.clone();
    edges.sort_unstable();
    edges.dedup();
    for [a, b] in edges {
        if a >= n || b >= n || a == b {
            return Err("invalid precedence".into());
        }
        successors[a].push(b);
        predecessors[b].push(a);
    }
    let mut degree: Vec<_> = predecessors.iter().map(Vec::len).collect();
    let mut order: Vec<_> = (0..n).filter(|&i| degree[i] == 0).collect();
    let mut cursor = 0;
    while cursor < order.len() {
        let i = order[cursor];
        cursor += 1;
        for &j in &successors[i] {
            degree[j] -= 1;
            if degree[j] == 0 {
                order.push(j);
            }
        }
    }
    if order.len() != n {
        return Err("cyclic precedence".into());
    }
    let mut earliest = vec![0; n];
    let mut lower = 0;
    for &i in &order {
        earliest[i] = predecessors[i]
            .iter()
            .map(|&j| earliest[j] + r.durations[j])
            .max()
            .unwrap_or(0);
        lower = lower.max(earliest[i] + r.durations[i]);
    }
    for (d, &cap) in r.capacities.iter().enumerate() {
        let work: i128 = r
            .demands
            .iter()
            .zip(&r.durations)
            .map(|(row, &t)| row[d] as i128 * t as i128)
            .sum();
        if cap > 0 {
            lower = lower.max(((work + cap as i128 - 1) / cap as i128) as usize);
        }
    }
    let mut tails = vec![0; n];
    for &i in order.iter().rev() {
        tails[i] = r.durations[i] + successors[i].iter().map(|&j| tails[j]).max().unwrap_or(0);
    }
    Ok(Data {
        durations: r.durations.clone(),
        demands: r.demands.clone(),
        capacities: r.capacities.clone(),
        successors,
        predecessors,
        horizon,
        lower,
        tails,
    })
}
fn validate(data: &Data, starts: &[usize]) -> Result<usize, String> {
    if starts.len() != data.durations.len()
        || starts
            .iter()
            .zip(&data.durations)
            .any(|(&t, &d)| t.checked_add(d).is_none_or(|v| v > data.horizon))
    {
        return Err("invalid starts".into());
    }
    for (i, js) in data.successors.iter().enumerate() {
        if js
            .iter()
            .any(|&j| starts[i] + data.durations[i] > starts[j])
        {
            return Err("precedence violation".into());
        }
    }
    for (r, &cap) in data.capacities.iter().enumerate() {
        let mut events = vec![];
        for (i, &start) in starts.iter().enumerate() {
            if data.durations[i] > 0 && data.demands[i][r] > 0 {
                events.push((start, data.demands[i][r]));
                events.push((start + data.durations[i], -data.demands[i][r]));
            }
        }
        events.sort_unstable();
        let mut current = 0;
        let mut cursor = 0;
        while cursor < events.len() {
            let time = events[cursor].0;
            while cursor < events.len() && events[cursor].0 == time {
                current += events[cursor].1;
                cursor += 1;
            }
            if current < 0 || current > cap {
                return Err("renewable capacity violation".into());
            }
        }
    }
    Ok(starts
        .iter()
        .zip(&data.durations)
        .map(|(&t, &d)| t + d)
        .max()
        .unwrap_or(0))
}
fn sgs(
    data: &Data,
    priority: &[i64],
    reverse: bool,
    deadline: Instant,
    profile: &mut Vec<i64>,
) -> Option<Vec<usize>> {
    let (pred, succ) = if reverse {
        (&data.successors, &data.predecessors)
    } else {
        (&data.predecessors, &data.successors)
    };
    let mut degree: Vec<_> = pred.iter().map(Vec::len).collect();
    let mut ready = BinaryHeap::new();
    for (i, &d) in degree.iter().enumerate() {
        if d == 0 {
            ready.push(Reverse((priority[i], i)));
        }
    }
    let mut starts = vec![0; degree.len()];
    let mut ends = vec![0; degree.len()];
    profile.resize(data.horizon * data.capacities.len(), 0);
    profile.fill(0);
    while let Some(Reverse((_, i))) = ready.pop() {
        if Instant::now() >= deadline {
            return None;
        }
        let duration = data.durations[i];
        let mut start = pred[i].iter().map(|&j| ends[j]).max().unwrap_or(0);
        if duration > 0 {
            'search: loop {
                if start + duration > data.horizon {
                    return None;
                }
                for r in 0..data.capacities.len() {
                    let demand = data.demands[i][r];
                    if demand == 0 {
                        continue;
                    }
                    for time in (start..start + duration).rev() {
                        if time % 1024 == 0 && Instant::now() >= deadline {
                            return None;
                        }
                        if profile[r * data.horizon + time] + demand > data.capacities[r] {
                            start = time + 1;
                            continue 'search;
                        }
                    }
                }
                break;
            }
            for r in 0..data.capacities.len() {
                let demand = data.demands[i][r];
                if demand > 0 {
                    for time in start..start + duration {
                        profile[r * data.horizon + time] += demand;
                    }
                }
            }
        }
        starts[i] = start;
        ends[i] = start + duration;
        for &j in &succ[i] {
            degree[j] -= 1;
            if degree[j] == 0 {
                ready.push(Reverse((priority[j], j)));
            }
        }
    }
    Some(starts)
}
fn span(data: &Data, starts: &[usize]) -> usize {
    starts
        .iter()
        .zip(&data.durations)
        .map(|(&t, &d)| t + d)
        .max()
        .unwrap_or(0)
}
fn justify(
    data: &Data,
    starts: &[usize],
    deadline: Instant,
    profile: &mut Vec<i64>,
) -> Option<Vec<usize>> {
    let backward_priority: Vec<_> = starts
        .iter()
        .zip(&data.durations)
        .map(|(&t, &d)| -((t + d) as i64))
        .collect();
    let backwards = sgs(data, &backward_priority, true, deadline, profile)?;
    let end = span(data, &backwards);
    let right: Vec<_> = backwards
        .iter()
        .zip(&data.durations)
        .map(|(&t, &d)| (end - t - d) as i64)
        .collect();
    let left = sgs(data, &right, false, deadline, profile)?;
    Some(if span(data, &left) <= span(data, starts) {
        left
    } else {
        starts.to_vec()
    })
}
// Priority orders need not themselves be topological: SGS admits only ready activities.
// Every operator therefore retains the original DAG and resource semantics.
fn adaptive_priority(
    data: &Data,
    current: &[usize],
    reference: &[usize],
    operator: usize,
    rng: &mut Rng,
) -> (Vec<i64>, bool) {
    let n = current.len();
    let mut order: Vec<_> = (0..n).collect();
    order.sort_unstable_by_key(|&i| (current[i], i));
    let mut rank = vec![0_i64; n];
    for (k, &i) in order.iter().enumerate() {
        rank[i] = k as i64;
    }
    match operator {
        0 => {
            // Sequence insertion changes ordering directly, including across large idle gaps.
            for _ in 0..(1 + rng.next((n / 12).max(1))) {
                let from = rng.next(n);
                let item = order.remove(from);
                let to = rng.next(n);
                order.insert(to, item);
            }
            for (k, &i) in order.iter().enumerate() {
                rank[i] = k as i64;
            }
            (rank, false)
        }
        1 => {
            // Blend independent rank orders without imposing extra precedence constraints.
            let mut other: Vec<_> = (0..n).collect();
            other.sort_unstable_by_key(|&i| (reference[i], i));
            let mut other_rank = vec![0_i64; n];
            for (k, &i) in other.iter().enumerate() {
                other_rank[i] = k as i64;
            }
            let weight = 1 + rng.next(4) as i64;
            for i in 0..n {
                rank[i] = weight * rank[i] + (5 - weight) * other_rank[i] + rng.next(4) as i64;
            }
            (rank, false)
        }
        2 => {
            // Right-to-left scheduling explores a different resource-resolution direction.
            let priority = current
                .iter()
                .zip(&data.durations)
                .map(|(&t, &d)| -((t + d) as i64) + rng.next((data.lower / 8).max(2)) as i64)
                .collect();
            (priority, true)
        }
        _ => {
            // Randomized longest-tail starts diversify away from the incumbent time ordering.
            let scale = (data.lower / 2).max(2);
            let priority = data
                .tails
                .iter()
                .map(|&tail| -(tail as i64) + rng.next(scale) as i64)
                .collect();
            (priority, false)
        }
    }
}

pub fn solve_project(request: ProjectRequest) -> Result<ProjectResponse, String> {
    let started = Instant::now();
    let data = Arc::new(prepare(&request)?);
    let initial = validate(&data, &request.starts)?;
    let deadline = started + Duration::from_millis(request.time_limit_ms);
    let best = Mutex::new(request.starts.clone());
    let best_value = AtomicUsize::new(initial);
    let log = Mutex::new(vec![ProjectImprovement {
        elapsed_ms: started.elapsed().as_millis(),
        objective: initial,
        starts: request.starts.clone(),
    }]);
    let iterations = AtomicU64::new(0);
    let schedules = AtomicU64::new(0);
    let calls: [AtomicU64; 4] = std::array::from_fn(|_| AtomicU64::new(0));
    let gains: [AtomicU64; 4] = std::array::from_fn(|_| AtomicU64::new(0));
    let elite = Mutex::new(vec![request.starts.clone()]);
    std::thread::scope(|scope| {
        for worker in 0..request.workers {
            let data = &data;
            let best = &best;
            let best_value = &best_value;
            let log = &log;
            let iterations = &iterations;
            let schedules = &schedules;
            let calls = &calls;
            let gains = &gains;
            let elite = &elite;
            let adaptive = request.adaptive && (request.workers == 1 || worker % 4 != 0);
            let seed = request.seed.wrapping_add(worker as u64 * 0x100000001b3);
            scope.spawn(move || {
                let mut rng = Rng::new(seed);
                let mut current = best.lock().unwrap().clone();
                let mut value = span(data, &current);
                let mut step = 0;
                let mut profile = Vec::new();
                let mut stalled = 0_usize;
                while Instant::now() < deadline && best_value.load(Ordering::Relaxed) > data.lower {
                    step += 1;
                    let operator = if adaptive { rng.next(4) } else { 0 };
                    let (priority, reverse) = if adaptive {
                        calls[operator].fetch_add(1, Ordering::Relaxed);
                        let reference = {
                            let pool = elite.lock().unwrap();
                            pool[rng.next(pool.len())].clone()
                        };
                        adaptive_priority(data, &current, &reference, operator, &mut rng)
                    } else {
                        let scale = (best_value.load(Ordering::Relaxed) as f64
                            / (8 + rng.next(90)) as f64)
                            .max(2.0);
                        let mut priority: Vec<_> = current.iter().map(|&t| t as i64).collect();
                        if step % 127 == 0 {
                            for p in &mut priority {
                                *p = rng.next(data.horizon.max(1)) as i64;
                            }
                        } else {
                            let count = (data.durations.len() / 8).max(2);
                            for _ in 0..count {
                                let i = rng.next(priority.len());
                                priority[i] += (scale * (2.0 * rng.real() - 1.0)) as i64;
                            }
                        }
                        (priority, false)
                    };
                    let Some(mut candidate) = sgs(data, &priority, reverse, deadline, &mut profile)
                    else {
                        break;
                    };
                    if reverse {
                        let end = span(data, &candidate);
                        candidate = candidate
                            .iter()
                            .zip(&data.durations)
                            .map(|(&t, &d)| end - t - d)
                            .collect();
                    }
                    schedules.fetch_add(1, Ordering::Relaxed);
                    let raw = span(data, &candidate);
                    if raw <= value + value / 20 || step % 5 == 0 {
                        let Some(justified) = justify(data, &candidate, deadline, &mut profile)
                        else {
                            break;
                        };
                        candidate = justified;
                        schedules.fetch_add(2, Ordering::Relaxed);
                    }
                    let score = span(data, &candidate);
                    stalled += 1;
                    if adaptive
                        && score
                            <= best_value.load(Ordering::Relaxed)
                                + best_value.load(Ordering::Relaxed) / 30
                    {
                        let mut pool = elite.lock().unwrap();
                        if !pool.contains(&candidate) {
                            if pool.len() >= 8 {
                                let remove = rng.next(pool.len());
                                pool.remove(remove);
                            }
                            pool.push(candidate.clone());
                        }
                    }
                    if score < best_value.load(Ordering::Relaxed) {
                        let mut incumbent = best.lock().unwrap();
                        if score < span(data, &incumbent) {
                            *incumbent = candidate.clone();
                            stalled = 0;
                            if adaptive {
                                gains[operator].fetch_add(1, Ordering::Relaxed);
                            }
                            best_value.store(score, Ordering::Relaxed);
                            let mut events = log.lock().unwrap();
                            if events.len() >= 16 {
                                events.remove(1);
                            }
                            events.push(ProjectImprovement {
                                elapsed_ms: started.elapsed().as_millis(),
                                objective: score,
                                starts: candidate.clone(),
                            });
                        }
                    }
                    let temperature = (best_value.load(Ordering::Relaxed) as f64
                        * 0.015
                        * (1.0 - (step % 2048) as f64 / 2048.0))
                        .max(0.5);
                    if score <= value
                        || rng.real() < ((value as f64 - score as f64) / temperature).exp()
                    {
                        current = candidate;
                        value = score;
                    }
                    if (adaptive && stalled >= 96)
                        || step % 256 == 0
                        || value
                            > best_value.load(Ordering::Relaxed)
                                + best_value.load(Ordering::Relaxed) / 20
                    {
                        current = if adaptive && rng.next(3) != 0 {
                            let pool = elite.lock().unwrap();
                            pool[rng.next(pool.len())].clone()
                        } else {
                            best.lock().unwrap().clone()
                        };
                        value = span(data, &current);
                        stalled = 0;
                    }
                    iterations.fetch_add(1, Ordering::Relaxed);
                }
            });
        }
    });
    let improvements = log.into_inner().unwrap();
    for event in &improvements {
        if validate(&data, &event.starts)? != event.objective {
            return Err("native objective mismatch".into());
        }
    }
    Ok(ProjectResponse {
        schema_version: 1,
        improvements,
        iterations: iterations.load(Ordering::Relaxed),
        schedules: schedules.load(Ordering::Relaxed),
        workers: request.workers,
        lower_bound: data.lower,
        proof_scope: "none",
        adaptive: request.adaptive,
        operator_calls: std::array::from_fn(|i| calls[i].load(Ordering::Relaxed)),
        operator_improvements: std::array::from_fn(|i| gains[i].load(Ordering::Relaxed)),
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    fn request() -> ProjectRequest {
        ProjectRequest {
            schema_version: 1,
            durations: vec![2, 2, 1],
            demands: vec![vec![1], vec![1], vec![2]],
            capacities: vec![2],
            precedence: vec![[0, 2], [1, 2]],
            starts: vec![0, 2, 4],
            seed: 42,
            workers: 2,
            time_limit_ms: 100,
            adaptive: false,
        }
    }
    #[test]
    fn all_diversification_moves_preserve_original_rules_and_reuse_workspace() {
        let mut rng = Rng::new(903);
        let deadline = Instant::now() + Duration::from_secs(2);
        let mut profile = Vec::new();
        for _ in 0..24 {
            let n = 7;
            let durations: Vec<_> = (0..n).map(|_| rng.next(4)).collect();
            let mut time = 0;
            let starts: Vec<_> = durations
                .iter()
                .map(|&d| {
                    let t = time;
                    time += d;
                    t
                })
                .collect();
            let mut edges = vec![];
            for i in 0..n {
                for j in i + 1..n {
                    if rng.next(5) == 0 {
                        edges.push([i, j]);
                    }
                }
            }
            let r = ProjectRequest {
                schema_version: 1,
                durations,
                demands: (0..n)
                    .map(|_| vec![rng.next(4) as i64, rng.next(3) as i64])
                    .collect(),
                capacities: vec![3, 2],
                precedence: edges,
                starts: starts.clone(),
                seed: 0,
                workers: 1,
                time_limit_ms: 10,
                adaptive: true,
            };
            let data = prepare(&r).unwrap();
            validate(&data, &starts).unwrap();
            for operator in 0..4 {
                let (priority, reverse) =
                    adaptive_priority(&data, &starts, &starts, operator, &mut rng);
                let mut generated = sgs(&data, &priority, reverse, deadline, &mut profile).unwrap();
                if reverse {
                    let end = span(&data, &generated);
                    generated = generated
                        .iter()
                        .zip(&data.durations)
                        .map(|(&t, &d)| end - t - d)
                        .collect();
                }
                let score = validate(&data, &generated).unwrap();
                let improved = justify(&data, &generated, deadline, &mut profile).unwrap();
                assert!(validate(&data, &improved).unwrap() <= score);
            }
        }
    }
    #[test]
    fn optional_policy_keeps_protocol_compatibility_and_deadlines() {
        let mut value = serde_json::to_value(serde_json::json!({
            "schema_version":1,"durations":[2,2,1],"demands":[[1],[1],[2]],"capacities":[2],
            "precedence":[[0,2],[1,2]],"starts":[0,2,4],"seed":42,"workers":1,"time_limit_ms":0
        }))
        .unwrap();
        let legacy: ProjectRequest = serde_json::from_value(value.clone()).unwrap();
        assert!(!legacy.adaptive);
        value["adaptive"] = serde_json::json!(true);
        let request: ProjectRequest = serde_json::from_value(value).unwrap();
        let data = prepare(&request).unwrap();
        assert!(sgs(&data, &[0, 1, 2], false, Instant::now(), &mut Vec::new()).is_none());
        let result = solve_project(request).unwrap();
        assert!(result.adaptive);
        assert_eq!(result.improvements.last().unwrap().objective, 5);
        assert_eq!(result.operator_calls, [0; 4]);
    }
    #[test]
    fn reaches_tiny_exhaustive_optimum() {
        let r = solve_project(request()).unwrap();
        assert_eq!(r.improvements.last().unwrap().objective, 3);
        assert_eq!(r.lower_bound, 3);
    }
    #[test]
    fn input_cycles_capacity_and_arithmetic_fail() {
        let mut r = request();
        r.precedence.push([2, 0]);
        assert!(solve_project(r).is_err());
        let mut r = request();
        r.starts = vec![0, 0, 1];
        assert!(solve_project(r).is_err());
        let mut r = request();
        r.durations[0] = usize::MAX;
        assert!(solve_project(r).is_err());
    }
    #[test]
    fn zero_duration_and_zero_budget_are_valid() {
        let mut r = request();
        r.time_limit_ms = 0;
        assert_eq!(
            solve_project(r)
                .unwrap()
                .improvements
                .last()
                .unwrap()
                .objective,
            5
        );
        let r = ProjectRequest {
            schema_version: 1,
            durations: vec![0, 0],
            demands: vec![vec![], vec![]],
            capacities: vec![],
            precedence: vec![[0, 1]],
            starts: vec![0, 0],
            seed: 0,
            workers: 1,
            time_limit_ms: 10,
            adaptive: false,
        };
        assert_eq!(
            solve_project(r)
                .unwrap()
                .improvements
                .last()
                .unwrap()
                .objective,
            0
        );
    }
}
