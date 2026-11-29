//! Native critical-path tabu generator. Produces feasible complete schedules only.
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, VecDeque};
use std::io::{self, Read};
use std::time::{Duration, Instant};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    durations: Vec<i64>,
    precedence: Vec<[usize; 2]>,
    orders: Vec<Vec<usize>>,
    seed: u64,
    time_limit_ms: u64,
}
#[derive(Serialize, Clone)]
struct Improvement {
    elapsed_ms: u128,
    objective: i64,
    orders: Vec<Vec<usize>>,
}
#[derive(Serialize)]
struct Output {
    schema_version: u32,
    improvements: Vec<Improvement>,
    iterations: u64,
}
struct Rng(u64);
impl Rng {
    fn next(&mut self, n: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 as usize) % n
    }
}
fn evaluate(r: &Input, orders: &[Vec<usize>]) -> Option<(i64, Vec<usize>)> {
    let n = r.durations.len();
    let mut adj = vec![vec![]; n];
    let mut degree = vec![0usize; n];
    for &[a, b] in &r.precedence {
        adj[a].push(b);
        degree[b] += 1;
    }
    for order in orders {
        for pair in order.windows(2) {
            adj[pair[0]].push(pair[1]);
            degree[pair[1]] += 1;
        }
    }
    let mut ready: VecDeque<usize> = (0..n).filter(|&i| degree[i] == 0).collect();
    let mut starts = vec![0i64; n];
    let mut parent = vec![None; n];
    let mut count = 0;
    while let Some(i) = ready.pop_front() {
        count += 1;
        let end = starts[i] + r.durations[i];
        for &j in &adj[i] {
            if end > starts[j] {
                starts[j] = end;
                parent[j] = Some(i);
            }
            degree[j] -= 1;
            if degree[j] == 0 {
                ready.push_back(j);
            }
        }
    }
    if count != n {
        return None;
    }
    let last = (0..n).max_by_key(|&i| starts[i] + r.durations[i])?;
    let cost = starts[last] + r.durations[last];
    let mut critical = vec![last];
    let mut i = last;
    while let Some(j) = parent[i] {
        critical.push(j);
        i = j;
    }
    critical.reverse();
    Some((cost, critical))
}
fn run(r: Input) -> Result<Output, String> {
    let start = Instant::now();
    let n = r.durations.len();
    if n == 0
        || n > 10000
        || r.orders.is_empty()
        || r.durations.iter().any(|&d| d <= 0)
        || r.durations
            .iter()
            .try_fold(0i64, |s, d| s.checked_add(*d))
            .is_none()
    {
        return Err("invalid durations or dimensions".into());
    }
    if r.precedence
        .iter()
        .any(|&[a, b]| a >= n || b >= n || a == b)
    {
        return Err("invalid precedence".into());
    }
    let mut owner = vec![usize::MAX; n];
    for (m, o) in r.orders.iter().enumerate() {
        for &i in o {
            if i >= n || owner[i] != usize::MAX {
                return Err("invalid machine partition".into());
            }
            owner[i] = m;
        }
    }
    if owner.contains(&usize::MAX) {
        return Err("unassigned operation".into());
    }
    let mut current = r.orders.clone();
    let (mut best, mut critical) = evaluate(&r, &current).ok_or("cyclic initial schedule")?;
    let mut best_orders = current.clone();
    let mut improvements = vec![Improvement {
        elapsed_ms: 0,
        objective: best,
        orders: current.clone(),
    }];
    let mut rng = Rng(r.seed.wrapping_add(0x9e3779b97f4a7c15));
    if rng.0 == 0 {
        rng.0 = 1;
    }
    let mut tabu: HashMap<(usize, usize), u64> = HashMap::new();
    let mut iterations = 0;
    while start.elapsed() < Duration::from_millis(r.time_limit_ms) {
        iterations += 1;
        let mut position = vec![0; n];
        for o in &current {
            for (p, &i) in o.iter().enumerate() {
                position[i] = p;
            }
        }
        let mut moves = vec![];
        for pair in critical.windows(2) {
            let (a, b) = (pair[0], pair[1]);
            if owner[a] == owner[b] && position[b] == position[a] + 1 {
                moves.push((owner[a], position[a]));
            }
        }
        for _ in 0..12 {
            let m = rng.next(current.len());
            if current[m].len() > 1 {
                moves.push((m, rng.next(current[m].len() - 1)));
            }
        }
        moves.sort_unstable();
        moves.dedup();
        let mut winner = None;
        for (m, p) in moves {
            if start.elapsed() >= Duration::from_millis(r.time_limit_ms) {
                break;
            }
            let a = current[m][p];
            let b = current[m][p + 1];
            let key = (a.min(b), a.max(b));
            current[m].swap(p, p + 1);
            if let Some((score, path)) = evaluate(&r, &current) {
                let allowed =
                    tabu.get(&key).is_none_or(|&until| until <= iterations) || score < best;
                if allowed
                    && winner
                        .as_ref()
                        .is_none_or(|(v, _, _, _): &(i64, usize, usize, Vec<usize>)| score < *v)
                {
                    winner = Some((score, m, p, path));
                }
            }
            current[m].swap(p, p + 1);
        }
        if let Some((score, m, p, path)) = winner {
            let a = current[m][p];
            let b = current[m][p + 1];
            current[m].swap(p, p + 1);
            critical = path;
            tabu.insert((a.min(b), a.max(b)), iterations + 5 + rng.next(10) as u64);
            if score < best {
                best = score;
                best_orders = current.clone();
                improvements.push(Improvement {
                    elapsed_ms: start.elapsed().as_millis(),
                    objective: best,
                    orders: current.clone(),
                });
            }
        } else {
            current = best_orders.clone();
            critical = evaluate(&r, &current).unwrap().1;
            tabu.clear();
        }
        if iterations % 500 == 0 {
            tabu.retain(|_, until| *until > iterations);
        }
    }
    Ok(Output {
        schema_version: 1,
        improvements,
        iterations,
    })
}
fn main() {
    let mut input = String::new();
    let result = io::stdin()
        .take(16 * 1024 * 1024 + 1)
        .read_to_string(&mut input)
        .map_err(|e| e.to_string())
        .and_then(|_| serde_json::from_str(&input).map_err(|e| e.to_string()))
        .and_then(run);
    match result {
        Ok(r) => println!("{}", serde_json::to_string(&r).unwrap()),
        Err(e) => {
            eprintln!("{}", serde_json::json!({"error":e}));
            std::process::exit(2);
        }
    }
}
