//! Native critical-path tabu generator. Produces feasible complete schedules only.
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, VecDeque};
use std::time::{Duration, Instant};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    durations: Vec<i64>,
    precedence: Vec<[usize; 2]>,
    orders: Vec<Vec<usize>>,
    seed: u64,
    time_limit_ms: u64,
    #[serde(default)]
    policy: Policy,
}
#[derive(Default, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum Policy {
    #[default]
    Adjacent,
    CriticalBlocks,
    CriticalBoundary,
}
#[derive(Serialize, Clone)]
struct Improvement {
    elapsed_ms: u128,
    objective: i64,
    orders: Vec<Vec<usize>>,
}
#[derive(Serialize)]
pub struct Response {
    schema_version: u32,
    improvements: Vec<Improvement>,
    iterations: u64,
    evaluations: u64,
    restarts: u64,
    policy: &'static str,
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
fn evaluate(r: &Request, orders: &[Vec<usize>]) -> Option<(i64, Vec<usize>)> {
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
fn legacy(r: Request) -> Result<Response, String> {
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
    Ok(Response {
        schema_version: 1,
        improvements,
        iterations,
        evaluations: 0,
        restarts: 0,
        policy: "adjacent",
    })
}

// Original implementation: exact DAG scoring of critical-block insertions,
// directed precedence retained throughout. Inspired by published block-search
// methods, not an implementation or reproduction of proprietary solver code.
type Score = (i64, usize, u128);
struct Workspace {
    successors: Vec<Vec<usize>>,
    base_degree: Vec<usize>,
    degree: Vec<usize>,
    next: Vec<Option<usize>>,
    head: Vec<i64>,
    tail: Vec<i64>,
    queue: Vec<usize>,
    evaluations: u64,
}
impl Workspace {
    fn new(r: &Request) -> Self {
        let n = r.durations.len();
        let mut successors = vec![vec![]; n];
        let mut base_degree = vec![0; n];
        for &[a, b] in &r.precedence {
            successors[a].push(b);
            base_degree[b] += 1;
        }
        Self {
            successors,
            base_degree,
            degree: vec![0; n],
            next: vec![None; n],
            head: vec![0; n],
            tail: vec![0; n],
            queue: Vec::with_capacity(n),
            evaluations: 0,
        }
    }
    fn evaluate(&mut self, r: &Request, orders: &[Vec<usize>], deadline: Instant) -> Option<Score> {
        self.evaluations += 1;
        self.degree.copy_from_slice(&self.base_degree);
        self.next.fill(None);
        self.head.fill(0);
        self.tail.fill(0);
        self.queue.clear();
        for order in orders {
            for pair in order.windows(2) {
                self.next[pair[0]] = Some(pair[1]);
                self.degree[pair[1]] += 1;
            }
        }
        self.queue
            .extend((0..self.degree.len()).filter(|&i| self.degree[i] == 0));
        let mut cursor = 0;
        while cursor < self.queue.len() {
            if cursor % 256 == 0 && Instant::now() >= deadline {
                return None;
            }
            let i = self.queue[cursor];
            cursor += 1;
            let end = self.head[i] + r.durations[i];
            for &j in self.successors[i].iter().chain(self.next[i].iter()) {
                self.head[j] = self.head[j].max(end);
                self.degree[j] -= 1;
                if self.degree[j] == 0 {
                    self.queue.push(j);
                }
            }
        }
        if cursor != r.durations.len() {
            return None;
        }
        let cost = (0..cursor)
            .map(|i| self.head[i] + r.durations[i])
            .max()
            .unwrap_or(0);
        for (k, &i) in self.queue.iter().rev().enumerate() {
            if k % 256 == 0 && Instant::now() >= deadline {
                return None;
            }
            self.tail[i] = r.durations[i]
                + self.successors[i]
                    .iter()
                    .chain(self.next[i].iter())
                    .map(|&j| self.tail[j])
                    .max()
                    .unwrap_or(0);
        }
        let critical = (0..cursor)
            .filter(|&i| self.head[i] + self.tail[i] == cost)
            .count();
        Some((cost, critical, self.head.iter().map(|&v| v as u128).sum()))
    }
    // Compact boundary swaps across the entire critical graph. Exact DAG
    // evaluation still decides feasibility and cost; no approximate score or
    // single critical-path assumption can discard a feasible incumbent.
    fn boundary_moves(&self, r: &Request, orders: &[Vec<usize>], cost: i64) -> Vec<Move> {
        let mut moves = vec![];
        for (m, order) in orders.iter().enumerate() {
            let mut begin = 0;
            while begin + 1 < order.len() {
                let mut end = begin;
                while end + 1 < order.len() {
                    let (a, b) = (order[end], order[end + 1]);
                    if self.head[a] + self.tail[a] != cost
                        || self.head[b] + self.tail[b] != cost
                        || self.head[a] + r.durations[a] != self.head[b]
                    {
                        break;
                    }
                    end += 1;
                }
                if end > begin {
                    moves.push(Move {
                        m,
                        from: begin,
                        to: begin + 1,
                    });
                    if end > begin + 1 {
                        moves.push(Move {
                            m,
                            from: end - 1,
                            to: end,
                        });
                    }
                }
                begin = end + 1;
            }
        }
        moves
    }
    fn moves(&self, r: &Request, orders: &[Vec<usize>], cost: i64, rng: &mut Rng) -> Vec<Move> {
        let mut moves = vec![];
        for (m, order) in orders.iter().enumerate() {
            let mut p = 0;
            while p + 1 < order.len() {
                let begin = p;
                while p + 1 < order.len() {
                    let (a, b) = (order[p], order[p + 1]);
                    if self.head[a] + self.tail[a] != cost
                        || self.head[b] + self.tail[b] != cost
                        || self.head[a] + r.durations[a] != self.head[b]
                    {
                        break;
                    }
                    p += 1;
                }
                if p > begin {
                    // Move either end through the block, or an interior operation
                    // to either boundary. Every resulting graph is scored exactly.
                    for q in begin..=p {
                        for (from, to) in [(begin, q), (p, q), (q, begin), (q, p)] {
                            if from != to {
                                moves.push(Move { m, from, to });
                            }
                        }
                    }
                }
                p += 1;
            }
        }
        for _ in 0..8 {
            let m = rng.next(orders.len());
            if orders[m].len() > 1 {
                let from = rng.next(orders[m].len());
                let to = rng.next(orders[m].len());
                if from != to {
                    moves.push(Move { m, from, to });
                }
            }
        }
        moves.sort_unstable();
        moves.dedup();
        moves
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
struct Move {
    m: usize,
    from: usize,
    to: usize,
}
impl Move {
    fn apply(self, orders: &mut [Vec<usize>]) {
        if self.from < self.to {
            orders[self.m][self.from..=self.to].rotate_left(1);
        } else {
            orders[self.m][self.to..=self.from].rotate_right(1);
        }
    }
    fn undo(self, orders: &mut [Vec<usize>]) {
        Self {
            m: self.m,
            from: self.to,
            to: self.from,
        }
        .apply(orders);
    }
    fn pairs(self, orders: &[Vec<usize>]) -> Vec<(usize, usize)> {
        let a = orders[self.m][self.from];
        (self.from.min(self.to)..=self.from.max(self.to))
            .filter(|&p| p != self.from)
            .map(|p| {
                let b = orders[self.m][p];
                (a.min(b), a.max(b))
            })
            .collect()
    }
}
fn construct(
    r: &Request,
    owner: &[usize],
    work: &Workspace,
    rng: &mut Rng,
    deadline: Instant,
) -> Option<Vec<Vec<usize>>> {
    let n = r.durations.len();
    let mut degree = work.base_degree.clone();
    let mut ready: Vec<_> = (0..n).filter(|&i| degree[i] == 0).collect();
    let mut release = vec![0_i64; n];
    let mut machine = vec![0_i64; r.orders.len()];
    let mut orders = vec![vec![]; r.orders.len()];
    let priorities: Vec<_> = (0..n).map(|_| rng.next(1_000_000)).collect();
    for _ in 0..n {
        if Instant::now() >= deadline {
            return None;
        }
        let &first = ready
            .iter()
            .min_by_key(|&&i| release[i].max(machine[owner[i]]) + r.durations[i])?;
        let finish = release[first].max(machine[owner[first]]) + r.durations[first];
        let m = owner[first];
        // Giffler-Thompson conflict set: preserve an active schedule while
        // random priorities explore different feasible machine permutations.
        let (p, &i) = ready
            .iter()
            .enumerate()
            .filter(|&(_, &i)| owner[i] == m && release[i].max(machine[m]) < finish)
            .min_by_key(|&(_, &i)| priorities[i])?;
        ready.swap_remove(p);
        let end = release[i].max(machine[m]) + r.durations[i];
        machine[m] = end;
        orders[m].push(i);
        for &j in &work.successors[i] {
            release[j] = release[j].max(end);
            degree[j] -= 1;
            if degree[j] == 0 {
                ready.push(j);
            }
        }
    }
    Some(orders)
}
fn critical_blocks(r: Request) -> Result<Response, String> {
    let started = Instant::now();
    let deadline = started + Duration::from_millis(r.time_limit_ms);
    let mut owner = vec![0; r.durations.len()];
    for (m, row) in r.orders.iter().enumerate() {
        for &i in row {
            owner[i] = m;
        }
    }
    // Initial feasibility and workspace setup are charged to the native deadline.
    // Keep the supplied feasible schedule even for a zero search budget.
    let (mut best, _) = evaluate(&r, &r.orders).ok_or("cyclic initial schedule")?;
    let mut current = r.orders.clone();
    let mut best_orders = current.clone();
    let lower_bound = evaluate(&r, &[])
        .ok_or("cyclic original precedence")?
        .0
        .max(
            r.orders
                .iter()
                .map(|row| row.iter().map(|&i| r.durations[i]).sum::<i64>())
                .max()
                .unwrap_or(0),
        );
    let mut output = Response {
        schema_version: 1,
        improvements: vec![Improvement {
            elapsed_ms: 0,
            objective: best,
            orders: current.clone(),
        }],
        iterations: 0,
        evaluations: 0,
        restarts: 0,
        policy: if r.policy == Policy::CriticalBoundary {
            "critical_boundary"
        } else {
            "critical_blocks"
        },
    };
    let mut work = Workspace::new(&r);
    let mut rng = Rng(r.seed.wrapping_add(0x9e3779b97f4a7c15));
    if rng.0 == 0 {
        rng.0 = 1;
    }
    let mut tabu: HashMap<(usize, usize), u64> = HashMap::new();
    let mut last_improvement = 0;
    let mut elite = vec![(best, current.clone())];
    while Instant::now() < deadline && best > lower_bound {
        let Some(score) = work.evaluate(&r, &current, deadline) else {
            break;
        };
        if score.0 < best {
            best = score.0;
            best_orders = current.clone();
            last_improvement = output.iterations;
            output.improvements.push(Improvement {
                elapsed_ms: started.elapsed().as_millis(),
                objective: best,
                orders: current.clone(),
            });
            elite.push((best, current.clone()));
            elite.sort_by_key(|e| e.0);
            elite.truncate(8);
        }
        let moves = if r.policy == Policy::CriticalBoundary && !output.iterations.is_multiple_of(32)
        {
            work.boundary_moves(&r, &current, score.0)
        } else {
            work.moves(&r, &current, score.0, &mut rng)
        };
        let mut winner: Option<(Score, Move)> = None;
        let mut equal = 0;
        output.iterations += 1;
        for movement in moves {
            if Instant::now() >= deadline {
                break;
            }
            let forbidden = movement.pairs(&current).iter().any(|key| {
                tabu.get(key)
                    .is_some_and(|&until| until > output.iterations)
            });
            movement.apply(&mut current);
            let trial = work.evaluate(&r, &current, deadline);
            movement.undo(&mut current);
            if let Some(value) = trial {
                if forbidden && value.0 >= best {
                    continue;
                }
                if winner.as_ref().is_none_or(|(s, _)| value < *s) {
                    winner = Some((value, movement));
                    equal = 1;
                } else if winner.as_ref().is_some_and(|(s, _)| value == *s) {
                    equal += 1;
                    if rng.next(equal) == 0 {
                        winner = Some((value, movement));
                    }
                }
            }
        }
        if Instant::now() >= deadline {
            break;
        }
        if let Some((score, movement)) = winner {
            let tenure = 8 + rng.next(12) as u64 + (r.durations.len() / 20).min(50) as u64;
            for key in movement.pairs(&current) {
                tabu.insert(key, output.iterations + tenure);
            }
            movement.apply(&mut current);
            if score.0 < best {
                best = score.0;
                best_orders = current.clone();
                last_improvement = output.iterations;
                output.improvements.push(Improvement {
                    elapsed_ms: started.elapsed().as_millis(),
                    objective: best,
                    orders: current.clone(),
                });
                elite.push((best, current.clone()));
                elite.sort_by_key(|e| e.0);
                elite.truncate(8);
            }
        }
        if winner.is_none()
            || output.iterations - last_improvement > 200 + 2 * r.durations.len() as u64
        {
            output.restarts += 1;
            tabu.clear();
            last_improvement = output.iterations;
            if output.restarts % 3 == 1 {
                if let Some(orders) = construct(&r, &owner, &work, &mut rng, deadline) {
                    current = orders;
                }
            } else {
                current = elite[rng.next(elite.len())].1.clone();
                // Reversible kicks preserve the machine partition. Invalid DAGs
                // are rolled back; the protected best schedule is never altered.
                for _ in 0..(3 + r.durations.len() / 30).min(20) {
                    if Instant::now() >= deadline {
                        break;
                    }
                    let m = rng.next(current.len());
                    let len = current[m].len();
                    if len < 2 {
                        continue;
                    }
                    let movement = Move {
                        m,
                        from: rng.next(len),
                        to: rng.next(len),
                    };
                    movement.apply(&mut current);
                    if work.evaluate(&r, &current, deadline).is_none() {
                        movement.undo(&mut current);
                    }
                }
            }
        }
        if output.iterations.is_multiple_of(500) {
            tabu.retain(|_, until| *until > output.iterations);
        }
    }
    if evaluate(&r, &best_orders).map(|s| s.0) != Some(best) {
        return Err("best schedule reconstruction mismatch".into());
    }
    output.evaluations = work.evaluations;
    Ok(output)
}
pub fn solve(r: Request) -> Result<Response, String> {
    let n = r.durations.len();
    if n == 0
        || n > 10000
        || r.orders.is_empty()
        || r.orders.len() > 10000
        || r.precedence.len() > 1_000_000
        || r.time_limit_ms > 86_400_000
        || r.durations.iter().any(|&d| d <= 0)
        || r.durations
            .iter()
            .try_fold(0_i64, |s, &d| s.checked_add(d))
            .is_none()
        || r.precedence
            .iter()
            .any(|&[a, b]| a >= n || b >= n || a == b)
    {
        return Err("invalid dimensions, durations or precedence".into());
    }
    let mut seen = vec![false; n];
    for row in &r.orders {
        for &i in row {
            if i >= n || seen[i] {
                return Err("invalid machine partition".into());
            }
            seen[i] = true;
        }
    }
    if seen.iter().any(|v| !*v) {
        return Err("unassigned operation".into());
    }
    if r.policy != Policy::Adjacent {
        critical_blocks(r)
    } else {
        legacy(r)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn example(policy: Policy) -> Request {
        Request {
            durations: vec![2, 1, 2, 1],
            precedence: vec![[0, 1], [2, 3]],
            orders: vec![vec![0, 3], vec![1, 2]],
            seed: 7,
            time_limit_ms: 20,
            policy,
        }
    }
    fn oracle(r: &Request, orders: &[Vec<usize>]) -> Option<i64> {
        let n = r.durations.len();
        let mut end = r.durations.clone();
        let edges: Vec<_> = r
            .precedence
            .iter()
            .copied()
            .chain(
                orders
                    .iter()
                    .flat_map(|row| row.windows(2).map(|p| [p[0], p[1]])),
            )
            .collect();
        for round in 0..n {
            let mut changed = false;
            for &[a, b] in &edges {
                if end[a] + r.durations[b] > end[b] {
                    end[b] = end[a] + r.durations[b];
                    changed = true;
                }
            }
            if !changed {
                return end.into_iter().max();
            }
            if round + 1 == n {
                return None;
            }
        }
        unreachable!()
    }
    fn permutations(a: &mut [usize], p: usize, out: &mut Vec<Vec<usize>>) {
        if p == a.len() {
            out.push(a.to_vec());
            return;
        }
        for i in p..a.len() {
            a.swap(p, i);
            permutations(a, p + 1, out);
            a.swap(p, i);
        }
    }
    #[test]
    fn workspace_and_reversible_insertions_match_independent_original_dag() {
        let r = Request {
            durations: vec![2, 4, 3, 1, 5, 2],
            precedence: vec![[0, 1], [2, 3], [4, 5]],
            orders: vec![vec![0, 3, 4], vec![1, 2, 5]],
            seed: 0,
            time_limit_ms: 0,
            policy: Policy::CriticalBlocks,
        };
        let mut left = vec![];
        let mut right = vec![];
        permutations(&mut [0, 3, 4], 0, &mut left);
        permutations(&mut [1, 2, 5], 0, &mut right);
        let mut work = Workspace::new(&r);
        let deadline = Instant::now() + Duration::from_secs(5);
        for a in &left {
            for b in &right {
                let mut orders = vec![a.clone(), b.clone()];
                let reference = oracle(&r, &orders);
                assert_eq!(work.evaluate(&r, &orders, deadline).map(|s| s.0), reference);
                if let Some(cost) = reference {
                    assert!(work.head.iter().zip(&work.tail).all(|(h, t)| h + t <= cost));
                    let mut moves = work.moves(&r, &orders, cost, &mut Rng(17));
                    moves.extend(work.boundary_moves(&r, &orders, cost));
                    for movement in moves {
                        let old = orders.clone();
                        movement.apply(&mut orders);
                        assert_eq!(
                            work.evaluate(&r, &orders, deadline).map(|s| s.0),
                            oracle(&r, &orders)
                        );
                        movement.undo(&mut orders);
                        assert_eq!(orders, old);
                    }
                }
            }
        }
    }
    #[test]
    fn restarts_and_returned_improvements_preserve_original_machine_and_precedence_rules() {
        for policy in [Policy::CriticalBlocks, Policy::CriticalBoundary] {
            let r = example(policy);
            let output = solve(r).unwrap();
            let check = example(Policy::CriticalBlocks);
            let mut previous = i64::MAX;
            for event in output.improvements {
                assert_eq!(oracle(&check, &event.orders), Some(event.objective));
                assert!(event.objective <= previous);
                previous = event.objective;
                for (m, row) in event.orders.iter().enumerate() {
                    for i in row {
                        assert!(check.orders[m].contains(i));
                    }
                }
            }
            assert_eq!(previous, 3);
            let mut work = Workspace::new(&check);
            let owner = vec![0, 1, 1, 0];
            let mut rng = Rng(19);
            let deadline = Instant::now() + Duration::from_secs(3);
            for _ in 0..50 {
                let orders = construct(&check, &owner, &work, &mut rng, deadline).unwrap();
                assert_eq!(
                    work.evaluate(&check, &orders, deadline).map(|s| s.0),
                    oracle(&check, &orders)
                );
            }
        }
    }
    #[test]
    fn zero_budget_and_invalid_inputs_keep_the_contract() {
        for policy in [
            Policy::Adjacent,
            Policy::CriticalBlocks,
            Policy::CriticalBoundary,
        ] {
            let mut r = example(policy);
            r.time_limit_ms = 0;
            let out = solve(r).unwrap();
            assert_eq!(out.improvements.len(), 1);
            assert_eq!(out.improvements[0].objective, 6);
        }
        let mut r = example(Policy::CriticalBlocks);
        r.orders[0] = vec![0, 0];
        assert!(solve(r).is_err());
        let mut r = example(Policy::CriticalBlocks);
        r.precedence.push([1, 0]);
        assert!(solve(r).is_err());
        let mut r = example(Policy::CriticalBlocks);
        r.durations = vec![i64::MAX, 1, 1, 1];
        assert!(solve(r).is_err());
        let mut r = example(Policy::CriticalBlocks);
        r.precedence.push([0, 99]);
        assert!(solve(r).is_err());
        assert!(serde_json::from_str::<Request>(r#"{"durations":[1],"precedence":[],"orders":[[0]],"seed":0,"time_limit_ms":0,"policy":"unknown"}"#).is_err());
    }
}
