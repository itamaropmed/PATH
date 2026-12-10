//! Weighted graph search with exact incident-edge flip deltas and bounded tabu restarts.
use serde::{Deserialize, Serialize};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub schema_version: u32,
    pub vertices: usize,
    pub edges: Vec<(usize, usize, i64)>,
    pub sides: Vec<u8>,
    pub workers: usize,
    pub seed: u64,
    pub time_limit_ms: u64,
}
#[derive(Serialize)]
pub struct Response {
    pub schema_version: u32,
    pub sides: Vec<u8>,
    pub objective: i64,
    pub flips: u64,
    pub restarts: u64,
    pub workers: usize,
    pub proof_scope: &'static str,
}
fn score(edges: &[(usize, usize, i64)], sides: &[u8]) -> i64 {
    edges
        .iter()
        .filter(|&&(a, b, _)| sides[a] != sides[b])
        .map(|&(_, _, w)| w)
        .sum()
}
fn gains(adj: &[Vec<(usize, i64)>], sides: &[u8]) -> Vec<i64> {
    adj.iter()
        .enumerate()
        .map(|(a, row)| {
            row.iter()
                .map(|&(b, w)| if sides[a] == sides[b] { w } else { -w })
                .sum()
        })
        .collect()
}
fn flip(adj: &[Vec<(usize, i64)>], sides: &mut [u8], delta: &mut [i64], v: usize) -> i64 {
    let gain = delta[v];
    for &(j, w) in &adj[v] {
        delta[j] += if sides[v] == sides[j] { -2 * w } else { 2 * w };
    }
    sides[v] ^= 1;
    delta[v] = -gain;
    gain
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
pub fn solve(r: Request) -> Result<Response, String> {
    let start = Instant::now();
    if r.schema_version != 1
        || r.vertices == 0
        || r.vertices > 100_000
        || r.edges.len() > 2_000_000
        || r.workers == 0
        || r.workers > 128
        || r.vertices * r.workers > 2_000_000
        || r.sides.len() != r.vertices
        || r.sides.iter().any(|&x| x > 1)
        || r.time_limit_ms > 86_400_000
    {
        return Err("unsupported graph dimensions, sides or limits".into());
    }
    if r.edges
        .iter()
        .any(|&(a, b, _)| a >= r.vertices || b >= r.vertices || a == b)
        || r.edges
            .iter()
            .map(|&(_, _, w)| w.unsigned_abs() as u128)
            .sum::<u128>()
            > i64::MAX as u128 / 4
    {
        return Err("invalid edge or integer envelope".into());
    }
    let initial = score(&r.edges, &r.sides);
    let mut adj = vec![vec![]; r.vertices];
    for &(a, b, w) in &r.edges {
        adj[a].push((b, w));
        adj[b].push((a, w));
    }
    let adj = Arc::new(adj);
    let best = Arc::new(Mutex::new((initial, r.sides.clone())));
    let limit = Duration::from_millis(r.time_limit_ms);
    let mut handles = vec![];
    for worker in 0..r.workers {
        let adj = adj.clone();
        let best = best.clone();
        let mut sides = r.sides.clone();
        let seed = r
            .seed
            .wrapping_add((worker as u64 + 1).wrapping_mul(0x9e3779b97f4a7c15));
        handles.push(std::thread::spawn(move || {
            let mut rng = Rng(seed.max(1));
            let mut delta = gains(&adj, &sides);
            let n = sides.len();
            let mut current = initial;
            let mut local_best = initial;
            let mut stale = 0;
            let mut iterations = 0;
            let mut restarts = 0;
            let mut tabu = vec![0u64; n];
            while start.elapsed() < limit {
                iterations += 1;
                let offset = rng.next(n);
                let mut chosen = None;
                for k in 0..n {
                    let v = (offset + k) % n;
                    if (tabu[v] <= iterations || current + delta[v] > local_best)
                        && chosen.is_none_or(|j: usize| delta[v] > delta[j])
                    {
                        chosen = Some(v);
                    }
                }
                let v = chosen.unwrap_or_else(|| rng.next(n));
                current += flip(&adj, &mut sides, &mut delta, v);
                tabu[v] = iterations + 5 + rng.next(10) as u64;
                if current > local_best {
                    local_best = current;
                    stale = 0;
                    let mut guard = best.lock().unwrap();
                    if current > guard.0 {
                        *guard = (current, sides.clone());
                    }
                } else {
                    stale += 1;
                }
                if stale > 200.max(3 * n) {
                    let saved = best.lock().unwrap();
                    sides.clone_from(&saved.1);
                    current = saved.0;
                    drop(saved);
                    delta = gains(&adj, &sides);
                    restarts += 1;
                    let changes = if restarts % 3 == 0 {
                        n
                    } else {
                        2 + (restarts as usize % n.max(2) / 8)
                    };
                    for _ in 0..changes {
                        let v = rng.next(n);
                        current += flip(&adj, &mut sides, &mut delta, v);
                    }
                    tabu.fill(0);
                    stale = 0;
                }
            }
            (iterations, restarts)
        }));
    }
    let mut flips = 0;
    let mut restarts = 0;
    for h in handles {
        let (a, b) = h.join().map_err(|_| "native graph worker failed")?;
        flips += a;
        restarts += b;
    }
    let best = best.lock().map_err(|_| "native graph state failed")?;
    Ok(Response {
        schema_version: 1,
        sides: best.1.clone(),
        objective: best.0,
        flips,
        restarts,
        workers: r.workers,
        proof_scope: "none",
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn every_delta_matches_full_recomputation_with_signed_parallel_edges() {
        let edges = vec![(0, 1, 3), (1, 2, -4), (0, 2, 5), (0, 1, -1)];
        let mut adj = vec![vec![]; 3];
        for &(a, b, w) in &edges {
            adj[a].push((b, w));
            adj[b].push((a, w));
        }
        for mask in 0..8 {
            let mut s: Vec<u8> = (0..3).map(|i| ((mask >> i) & 1) as u8).collect();
            let mut d = gains(&adj, &s);
            for v in [0, 2, 1, 0, 1, 2] {
                let old = score(&edges, &s);
                let gain = flip(&adj, &mut s, &mut d, v);
                assert_eq!(score(&edges, &s) - old, gain);
                assert_eq!(d, gains(&adj, &s));
            }
        }
    }
    #[test]
    fn zero_budget_preserves_warm_and_overflow_is_rejected() {
        let r = Request {
            schema_version: 1,
            vertices: 2,
            edges: vec![(0, 1, -4)],
            sides: vec![0, 0],
            workers: 2,
            seed: 0,
            time_limit_ms: 0,
        };
        let s = solve(r).unwrap();
        assert_eq!(s.objective, 0);
        assert_eq!(s.flips, 0);
        assert!(
            solve(Request {
                schema_version: 1,
                vertices: 2,
                edges: vec![(0, 1, i64::MAX)],
                sides: vec![0, 0],
                workers: 1,
                seed: 0,
                time_limit_ms: 1
            })
            .is_err()
        );
    }
}
