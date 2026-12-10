//! Structured discrete search: exact local deltas, bounded diversification, shared incumbents.
use serde::{Deserialize, Serialize};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[derive(Clone, Deserialize, Serialize, PartialEq)]
#[serde(tag = "family", rename_all = "snake_case", deny_unknown_fields)]
pub enum Instance {
    Flp {
        distance: Vec<Vec<i64>>,
        p: usize,
    },
    Car {
        counts: Vec<usize>,
        options: Vec<Vec<i64>>,
        limits: Vec<i64>,
        windows: Vec<usize>,
    },
    Social {
        groups: usize,
        group_size: usize,
        weeks: usize,
    },
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub schema_version: u32,
    pub instance: Instance,
    pub solution: Vec<Vec<usize>>,
    pub workers: usize,
    pub seed: u64,
    pub time_limit_ms: u64,
    pub move_limit: u64,
    #[serde(default)]
    pub continuation: Option<Continuation>,
}
#[derive(Serialize)]
pub struct Response {
    pub schema_version: u32,
    pub solution: Vec<Vec<usize>>,
    pub objective: i64,
    pub workers: usize,
    pub moves: u64,
    pub restarts: u64,
    pub tie_updates: u64,
    pub elapsed_ms: u128,
    pub proof_scope: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub continuation: Option<Continuation>,
}
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct WorkerContinuation {
    pub solution: Vec<Vec<usize>>,
    pub rng_state: u64,
    pub stale: u64,
    pub iterations: u64,
    pub local_best: i64,
}
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Continuation {
    pub schema_version: u32,
    pub instance: Instance,
    pub workers: Vec<WorkerContinuation>,
}
impl Continuation {
    fn validate(&self, instance: &Instance, workers: usize) -> Result<(), String> {
        if self.schema_version != 1 || self.instance != *instance || self.workers.len() != workers {
            return Err("continuation instance/worker mismatch".into());
        }
        let max_stale = match instance {
            Instance::Car { .. } => 8000,
            Instance::Social { .. } => 4000,
            _ => return Err("continuation unsupported for family".into()),
        };
        for worker in &self.workers {
            let objective = instance.score(&worker.solution)?;
            if worker.rng_state == 0
                || worker.stale > max_stale
                || worker.iterations > 1_000_000_000_000
                || worker.local_best < 0
                || worker.local_best > objective
            {
                return Err("invalid continuation trajectory".into());
            }
        }
        Ok(())
    }
}
struct Rng(u64);
impl Rng {
    fn next(&mut self, n: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 as usize) % n
    }
    fn unit(&mut self) -> f64 {
        self.next(1_000_000) as f64 / 1_000_000.0
    }
    fn shuffle(&mut self, row: &mut [usize]) {
        for i in (1..row.len()).rev() {
            row.swap(i, self.next(i + 1));
        }
    }
}
fn pen(v: i64) -> i64 {
    (v - 1).max(0)
}
fn pair(a: usize, b: usize, n: usize) -> usize {
    a.min(b) * n + a.max(b)
}
impl Instance {
    fn valid(&self, workers: usize) -> bool {
        match self {
            Self::Flp { distance, p } => {
                let n = distance.len();
                n > 0
                    && n <= 2000
                    && n * n <= 2_000_000
                    && *p > 0
                    && *p <= n
                    && distance.iter().all(|r| {
                        r.len() == n && r.iter().all(|v| *v >= 0 && *v <= 1_000_000_000_000)
                    })
            }
            Self::Car {
                counts,
                options,
                limits,
                windows,
            } => {
                if counts.is_empty() || counts.len() > 1000 || counts.iter().any(|&v| v > 3000) {
                    return false;
                }
                let n: usize = counts.iter().sum();
                let o = limits.len();
                n > 0
                    && n <= 3000
                    && o > 0
                    && o <= 100
                    && options.len() == counts.len()
                    && options
                        .iter()
                        .all(|r| r.len() == o && r.iter().all(|&v| v == 0 || v == 1))
                    && windows.len() == o
                    && windows
                        .iter()
                        .zip(limits)
                        .all(|(&q, &p)| q > 0 && q <= n && p >= 0 && p <= q as i64)
                    && workers * n * o <= 16_000_000
            }
            Self::Social {
                groups,
                group_size,
                weeks,
            } => {
                *groups > 0
                    && *groups <= 40
                    && *group_size > 0
                    && *group_size <= 40
                    && *weeks > 0
                    && *weeks <= 40
                    && groups * group_size <= 200
                    && workers * (groups * group_size).pow(2) <= 4_000_000
            }
        }
    }
    fn score(&self, solution: &[Vec<usize>]) -> Result<i64, String> {
        match self {
            Self::Flp { distance, p } => {
                if solution.len() != 1 || solution[0].is_empty() || solution[0].len() > *p {
                    return Err("invalid open-site count".into());
                }
                let mut seen = vec![false; distance.len()];
                for &v in &solution[0] {
                    if v >= seen.len() || seen[v] {
                        return Err("invalid open site".into());
                    }
                    seen[v] = true;
                }
                Ok(distance
                    .iter()
                    .map(|r| solution[0].iter().map(|&v| r[v]).min().unwrap())
                    .sum())
            }
            Self::Car {
                counts,
                options,
                limits,
                windows,
            } => {
                let n: usize = counts.iter().sum();
                if solution.len() != 1 || solution[0].len() != n {
                    return Err("invalid car sequence size".into());
                }
                let mut observed = vec![0; counts.len()];
                for &v in &solution[0] {
                    if v >= counts.len() {
                        return Err("invalid car class".into());
                    }
                    observed[v] += 1;
                }
                if observed != *counts {
                    return Err("car multiplicities changed".into());
                }
                let mut score = 0;
                for (o, (&p, &q)) in limits.iter().zip(windows).enumerate() {
                    let mut load: i64 = solution[0][..q].iter().map(|&c| options[c][o]).sum();
                    score += (load - p).max(0);
                    for i in q..n {
                        load += options[solution[0][i]][o] - options[solution[0][i - q]][o];
                        score += (load - p).max(0);
                    }
                }
                Ok(score)
            }
            Self::Social {
                groups,
                group_size,
                weeks,
            } => {
                let n = groups * group_size;
                if solution.len() != *weeks {
                    return Err("invalid week count".into());
                }
                let mut meets = vec![0_i64; n * n];
                for row in solution {
                    if row.len() != n {
                        return Err("invalid golfer count".into());
                    }
                    let mut count = vec![0; *groups];
                    for &v in row {
                        if v >= *groups {
                            return Err("invalid group".into());
                        }
                        count[v] += 1;
                    }
                    if count.iter().any(|v| *v != *group_size) {
                        return Err("group size changed".into());
                    }
                    for a in 0..n {
                        for b in a + 1..n {
                            if row[a] == row[b] {
                                meets[pair(a, b, n)] += 1;
                            }
                        }
                    }
                }
                Ok(meets.iter().map(|&v| pen(v)).sum())
            }
        }
    }
    fn lower_bound(&self) -> i64 {
        match self {
            Self::Flp { distance, .. } => distance.iter().map(|r| *r.iter().min().unwrap()).sum(),
            Self::Car { .. } => 0,
            Self::Social {
                groups,
                group_size,
                weeks,
            } => {
                let n = groups * group_size;
                (weeks * n * (group_size - 1) / 2).saturating_sub(n * (n - 1) / 2) as i64
            }
        }
    }
}
// Threshold bitsets turn repeated binary-window penalty deltas into popcounts.
// Loads are still maintained exactly and independently rescored before export.
struct CarState {
    sequence: Vec<usize>,
    loads: Vec<Vec<i64>>,
    at_limit: Vec<Vec<u64>>,
    over_limit: Vec<Vec<u64>>,
    objective: i64,
}
fn mark(bits: &mut [u64], i: usize, yes: bool) {
    let bit = 1_u64 << (i % 64);
    if yes {
        bits[i / 64] |= bit;
    } else {
        bits[i / 64] &= !bit;
    }
}
fn range_count(bits: &[u64], lo: usize, hi: usize) -> i64 {
    if lo > hi {
        return 0;
    }
    let (a, b) = (lo / 64, hi / 64);
    let left = u64::MAX << (lo % 64);
    let right = u64::MAX >> (63 - hi % 64);
    if a == b {
        return (bits[a] & left & right).count_ones() as i64;
    }
    (bits[a] & left).count_ones() as i64
        + bits[a + 1..b]
            .iter()
            .map(|v| v.count_ones() as i64)
            .sum::<i64>()
        + (bits[b] & right).count_ones() as i64
}
impl CarState {
    fn new(sequence: Vec<usize>, options: &[Vec<i64>], limits: &[i64], windows: &[usize]) -> Self {
        let loads = windows
            .iter()
            .enumerate()
            .map(|(o, &q)| {
                let mut load: i64 = sequence[..q].iter().map(|&c| options[c][o]).sum();
                let mut row = Vec::with_capacity(sequence.len() - q + 1);
                row.push(load);
                for i in q..sequence.len() {
                    load += options[sequence[i]][o] - options[sequence[i - q]][o];
                    row.push(load);
                }
                row
            })
            .collect::<Vec<_>>();
        let objective = loads
            .iter()
            .zip(limits)
            .map(|(r, p)| r.iter().map(|v| (v - p).max(0)).sum::<i64>())
            .sum();
        let mut at_limit = Vec::new();
        let mut over_limit = Vec::new();
        for (row, &p) in loads.iter().zip(limits) {
            let mut ge = vec![0; row.len().div_ceil(64)];
            let mut gt = ge.clone();
            for (i, &load) in row.iter().enumerate() {
                mark(&mut ge, i, load >= p);
                mark(&mut gt, i, load > p);
            }
            at_limit.push(ge);
            over_limit.push(gt);
        }
        Self {
            sequence,
            loads,
            at_limit,
            over_limit,
            objective,
        }
    }
    fn affected(a: usize, b: usize, n: usize, q: usize) -> impl Iterator<Item = usize> {
        let lo = a.saturating_add(1).saturating_sub(q);
        let hi = a.min(n - q);
        let lb = b.saturating_add(1).saturating_sub(q);
        let hb = b.min(n - q);
        (lo..=hi).chain((lb..=hb).filter(move |s| *s < lo || *s > hi))
    }
    fn delta(
        &self,
        a: usize,
        b: usize,
        options: &[Vec<i64>],
        _limits: &[i64],
        windows: &[usize],
    ) -> i64 {
        let n = self.sequence.len();
        let mut delta = 0;
        for (o, &q) in windows.iter().enumerate() {
            let d = options[self.sequence[b]][o] - options[self.sequence[a]][o];
            if d == 0 {
                continue;
            }
            let (la, ha) = ((a + 1).saturating_sub(q), a.min(n - q));
            let (lb, hb) = ((b + 1).saturating_sub(q), b.min(n - q));
            let (li, hi) = (la.max(lb), ha.min(hb));
            let (positive, negative) = if d > 0 {
                (&self.at_limit[o], &self.over_limit[o])
            } else {
                (&self.over_limit[o], &self.at_limit[o])
            };
            // Windows containing both positions cancel, including full-length windows.
            let first = range_count(positive, la, ha) - range_count(positive, li, hi);
            let second = range_count(negative, lb, hb) - range_count(negative, li, hi);
            delta += d * (first - second);
        }
        delta
    }
    fn relocate_delta(
        &self,
        a: usize,
        b: usize,
        options: &[Vec<i64>],
        limits: &[i64],
        windows: &[usize],
    ) -> i64 {
        if a == b {
            return 0;
        }
        let n = self.sequence.len();
        let mut delta = 0;
        for (o, (&p, &q)) in limits.iter().zip(windows).enumerate() {
            let lo = (a.min(b) + 1).saturating_sub(q);
            let hi = a.max(b).min(n - q);
            for start in lo..=hi {
                let end = start + q - 1;
                let mut change = 0;
                if a < b {
                    let (left, right) = (start.max(a), end.min(b - 1));
                    if left <= right {
                        change +=
                            options[self.sequence[right + 1]][o] - options[self.sequence[left]][o];
                    }
                } else {
                    let (left, right) = (start.max(b + 1), end.min(a));
                    if left <= right {
                        change +=
                            options[self.sequence[left - 1]][o] - options[self.sequence[right]][o];
                    }
                }
                if start <= b && b <= end {
                    change += options[self.sequence[a]][o] - options[self.sequence[b]][o];
                }
                let old = self.loads[o][start];
                delta += (old + change - p).max(0) - (old - p).max(0);
            }
        }
        delta
    }
    fn relocate(
        &mut self,
        a: usize,
        b: usize,
        options: &[Vec<i64>],
        limits: &[i64],
        windows: &[usize],
    ) {
        let value = self.sequence.remove(a);
        self.sequence.insert(b, value);
        // Accepted shifts rebuild in O(options * positions), preserving the exact caches.
        *self = Self::new(std::mem::take(&mut self.sequence), options, limits, windows);
    }
    fn apply(
        &mut self,
        a: usize,
        b: usize,
        options: &[Vec<i64>],
        limits: &[i64],
        windows: &[usize],
    ) {
        let delta = self.delta(a, b, options, limits, windows);
        for (o, &q) in windows.iter().enumerate() {
            let d = options[self.sequence[b]][o] - options[self.sequence[a]][o];
            if d == 0 {
                continue;
            }
            for s in Self::affected(a, b, self.sequence.len(), q) {
                let change = d * (i64::from(s <= a && a < s + q) - i64::from(s <= b && b < s + q));
                if change == 0 {
                    continue;
                }
                self.loads[o][s] += change;
                mark(&mut self.at_limit[o], s, self.loads[o][s] >= limits[o]);
                mark(&mut self.over_limit[o], s, self.loads[o][s] > limits[o]);
            }
        }
        self.sequence.swap(a, b);
        self.objective += delta;
    }
}
struct SocialState {
    rows: Vec<Vec<usize>>,
    meets: Vec<i64>,
    objective: i64,
    n: usize,
}
impl SocialState {
    fn new(rows: Vec<Vec<usize>>) -> Self {
        let n = rows[0].len();
        let mut meets = vec![0; n * n];
        for row in &rows {
            for a in 0..n {
                for b in a + 1..n {
                    if row[a] == row[b] {
                        meets[pair(a, b, n)] += 1;
                    }
                }
            }
        }
        let objective = meets.iter().map(|&v| pen(v)).sum();
        Self {
            rows,
            meets,
            objective,
            n,
        }
    }
    fn delta(&self, w: usize, a: usize, b: usize) -> i64 {
        let row = &self.rows[w];
        let ga = row[a];
        let gb = row[b];
        if ga == gb {
            return 0;
        }
        let mut delta = 0;
        for (c, &gc) in row.iter().enumerate() {
            if c == a || c == b {
                continue;
            }
            let d = i64::from(gc == gb) - i64::from(gc == ga);
            if d != 0 {
                let ac = self.meets[pair(a, c, self.n)];
                let bc = self.meets[pair(b, c, self.n)];
                delta += pen(ac + d) - pen(ac) + pen(bc - d) - pen(bc);
            }
        }
        delta
    }
    fn apply(&mut self, w: usize, a: usize, b: usize) {
        let delta = self.delta(w, a, b);
        let row = &self.rows[w];
        let ga = row[a];
        let gb = row[b];
        if ga == gb {
            return;
        }
        for (c, &gc) in row.iter().enumerate() {
            if c == a || c == b {
                continue;
            }
            let d = i64::from(gc == gb) - i64::from(gc == ga);
            self.meets[pair(a, c, self.n)] += d;
            self.meets[pair(b, c, self.n)] -= d;
        }
        self.rows[w].swap(a, b);
        self.objective += delta;
    }
}
fn flp_deltas(
    distance: &[Vec<i64>],
    owner: &[usize],
    first: &[i64],
    second: &[i64],
    p: usize,
    h: usize,
) -> Vec<i64> {
    let mut base = 0;
    let mut loss = vec![0; p];
    for i in 0..distance.len() {
        let dh = distance[i][h];
        base += dh.min(first[i]) - first[i];
        loss[owner[i]] += dh.min(second[i]) - dh.min(first[i]);
    }
    loss.iter().map(|correction| base + correction).collect()
}
struct Search<'a> {
    instance: &'a Instance,
    best: Arc<Mutex<(i64, Vec<Vec<usize>>)>>,
    stop: Arc<AtomicBool>,
    tie_updates: Arc<AtomicU64>,
    deadline: Instant,
    limit: u64,
    rng: Rng,
    moves: u64,
    restarts: u64,
}
impl Search<'_> {
    fn snapshot(
        &self,
        solution: Vec<Vec<usize>>,
        stale: u64,
        iterations: u64,
        local_best: i64,
    ) -> WorkerContinuation {
        WorkerContinuation {
            solution,
            rng_state: self.rng.0,
            stale,
            iterations,
            local_best,
        }
    }
    fn active(&self) -> bool {
        self.moves < self.limit
            && Instant::now() < self.deadline
            && !self.stop.load(Ordering::Relaxed)
    }
    fn publish(&self, value: i64, solution: &[Vec<usize>]) {
        let mut best = self.best.lock().unwrap();
        if value < best.0 {
            *best = (value, solution.to_vec());
        } else if value == best.0 && self.moves.is_multiple_of(97) && solution != best.1 {
            best.1 = solution.to_vec();
            self.tie_updates.fetch_add(1, Ordering::Relaxed);
        }
        if best.0 == self.instance.lower_bound() {
            self.stop.store(true, Ordering::Relaxed);
        }
    }
    fn publish_row(&self, value: i64, row: &[usize]) {
        let mut best = self.best.lock().unwrap();
        if value < best.0 {
            *best = (value, vec![row.to_vec()]);
        } else if value == best.0 && self.moves.is_multiple_of(97) && row != best.1[0] {
            best.1 = vec![row.to_vec()];
            self.tie_updates.fetch_add(1, Ordering::Relaxed);
        }
        if best.0 == self.instance.lower_bound() {
            self.stop.store(true, Ordering::Relaxed);
        }
    }
    fn flp(&mut self, mut opened: Vec<usize>, distance: &[Vec<i64>], p: usize) {
        let n = distance.len();
        while opened.len() < p {
            let h = (0..n)
                .filter(|v| !opened.contains(v))
                .min_by_key(|&h| {
                    distance
                        .iter()
                        .map(|row| row[h].min(*opened.iter().map(|&v| &row[v]).min().unwrap()))
                        .sum::<i64>()
                })
                .unwrap();
            opened.push(h);
            if !self.active() {
                return;
            }
        }
        let mut stagnant = 0;
        while self.active() {
            let mut owner = vec![0; n];
            let mut first = vec![0; n];
            let mut second = vec![i64::MAX / 4; n];
            for (i, row) in distance.iter().enumerate() {
                first[i] = row[opened[0]];
                for (j, &site) in opened.iter().enumerate().skip(1) {
                    if row[site] < first[i] {
                        second[i] = first[i];
                        first[i] = row[site];
                        owner[i] = j;
                    } else {
                        second[i] = second[i].min(row[site]);
                    }
                }
            }
            let current: i64 = first.iter().sum();
            self.publish_row(current, &opened);
            let mut best_delta = 0;
            let mut swap = None;
            for (h, _) in distance.iter().enumerate() {
                if !self.active() {
                    return;
                }
                if opened.contains(&h) {
                    continue;
                }
                for (j, delta) in flp_deltas(distance, &owner, &first, &second, p, h)
                    .into_iter()
                    .enumerate()
                {
                    self.moves += 1;
                    if delta < best_delta {
                        best_delta = delta;
                        swap = Some((j, h));
                    }
                }
            }
            if let Some((j, h)) = swap {
                opened[j] = h;
                stagnant = 0;
            } else {
                self.restarts += 1;
                stagnant += 1;
                if n == p {
                    return;
                }
                if stagnant % 4 == 0 {
                    opened = (0..n).collect();
                    self.rng.shuffle(&mut opened);
                    opened.truncate(p);
                } else {
                    opened = self.best.lock().unwrap().1[0].clone();
                    for _ in 0..(1 + self.rng.next(p.min(4))) {
                        let j = self.rng.next(p);
                        let mut h = self.rng.next(n);
                        while opened.contains(&h) {
                            h = self.rng.next(n);
                        }
                        opened[j] = h;
                    }
                }
            }
        }
    }
    fn car(
        &mut self,
        sequence: Vec<usize>,
        options: &[Vec<i64>],
        limits: &[i64],
        windows: &[usize],
        resume: Option<&WorkerContinuation>,
    ) -> WorkerContinuation {
        let mut state = CarState::new(sequence, options, limits, windows);
        let n = state.sequence.len();
        let mut stale = resume.map_or(0, |v| v.stale);
        let mut local = resume.map_or(state.objective, |v| v.local_best);
        let mut bad_windows = Vec::<(usize, usize)>::new();
        let mut iterations = resume.map_or(0, |v| v.iterations);
        if n < 2 {
            return self.snapshot(vec![state.sequence], stale, iterations, local);
        }
        'search: while self.active() {
            self.publish_row(state.objective, &state.sequence);
            if iterations.is_multiple_of(32) || bad_windows.is_empty() {
                bad_windows.clear();
                for (o, row) in state.loads.iter().enumerate() {
                    for (start, &v) in row.iter().enumerate() {
                        if v > limits[o] {
                            bad_windows.push((o, start));
                        }
                    }
                }
            }
            iterations += 1;
            let mut a = self.rng.next(n);
            let mut critical = None;
            for _ in 0..8 {
                if bad_windows.is_empty() {
                    break;
                }
                let (o, start) = bad_windows[self.rng.next(bad_windows.len())];
                if state.loads[o][start] <= limits[o] {
                    continue;
                }
                let begin = self.rng.next(windows[o]);
                for offset in 0..windows[o] {
                    let pos = start + (begin + offset) % windows[o];
                    if options[state.sequence[pos]][o] == 1 {
                        a = pos;
                        critical = Some(o);
                        break;
                    }
                }
                if critical.is_some() {
                    break;
                }
            }
            let mut choice = None;
            let mut best_delta = i64::MAX;
            for _ in 0..32 {
                if !self.active() {
                    break 'search;
                }
                let b = self.rng.next(n);
                if state.sequence[a] == state.sequence[b]
                    || critical.is_some_and(|o| options[state.sequence[b]][o] != 0)
                {
                    continue;
                }
                let delta = state.delta(a, b, options, limits, windows);
                self.moves += 1;
                if delta < best_delta {
                    best_delta = delta;
                    choice = Some((b, false));
                }
            }
            // Relocations change a whole ordered segment, not only two endpoints.
            // Sample them on plateaus to complement cheap critical-window swaps.
            if iterations.is_multiple_of(8) && stale > 64 {
                for _ in 0..8 {
                    if !self.active() {
                        break 'search;
                    }
                    let b = self.rng.next(n);
                    let delta = state.relocate_delta(a, b, options, limits, windows);
                    self.moves += 1;
                    if delta < best_delta {
                        best_delta = delta;
                        choice = Some((b, true));
                    }
                }
            }
            if iterations.is_multiple_of(128) && stale > 128 {
                let mut candidate = state.sequence.clone();
                let b = self.rng.next(n);
                match self.rng.next(3) {
                    0 => {
                        let item = candidate.remove(a);
                        candidate.insert(b, item);
                    }
                    1 => candidate[a.min(b)..=a.max(b)].reverse(),
                    _ => {
                        let c = self.rng.next(n);
                        candidate.swap(a, b);
                        candidate.swap(b, c);
                    }
                }
                let trial = CarState::new(candidate, options, limits, windows);
                self.moves += 1;
                if trial.objective <= state.objective || self.rng.unit() < 0.04 {
                    state = trial;
                    choice = None;
                }
            }
            let temp = 0.2 + 2.0 * (1.0 - (stale % 4000) as f64 / 4000.0);
            if let Some((b, relocate)) = choice
                && (best_delta <= 0 || self.rng.unit() < (-best_delta as f64 / temp).exp())
            {
                if relocate {
                    state.relocate(a, b, options, limits, windows);
                } else {
                    state.apply(a, b, options, limits, windows);
                }
            }
            stale += 1;
            if state.objective < local {
                local = state.objective;
                stale = 0;
            }
            if stale > 8000 {
                self.restarts += 1;
                let mut sequence = self.best.lock().unwrap().1[0].clone();
                for _ in 0..(2 + self.rng.next(n.min(12))) {
                    let a = self.rng.next(n);
                    let b = self.rng.next(n);
                    sequence.swap(a, b);
                }
                state = CarState::new(sequence, options, limits, windows);
                local = state.objective;
                stale = 0;
            }
        }
        self.publish_row(state.objective, &state.sequence);
        self.snapshot(vec![state.sequence], stale, iterations, local)
    }
    fn social(
        &mut self,
        rows: Vec<Vec<usize>>,
        resume: Option<&WorkerContinuation>,
    ) -> WorkerContinuation {
        let mut state = SocialState::new(rows);
        let weeks = state.rows.len();
        let mut stale = resume.map_or(0, |v| v.stale);
        let mut local = resume.map_or(state.objective, |v| v.local_best);
        let mut bad_pairs = Vec::<(usize, usize)>::new();
        let mut iterations = resume.map_or(0, |v| v.iterations);
        if weeks < 2 || state.n < 2 {
            return self.snapshot(state.rows, stale, iterations, local);
        }
        'search: while self.active() {
            self.publish(state.objective, &state.rows);
            if iterations.is_multiple_of(32) || bad_pairs.is_empty() {
                bad_pairs.clear();
                for a in 0..state.n {
                    for b in a + 1..state.n {
                        if state.meets[pair(a, b, state.n)] > 1 {
                            bad_pairs.push((a, b));
                        }
                    }
                }
            }
            iterations += 1;
            let mut w = 1 + self.rng.next(weeks - 1);
            let mut a = self.rng.next(state.n);
            for _ in 0..8 {
                if bad_pairs.is_empty() {
                    break;
                }
                let (aa, bb) = bad_pairs[self.rng.next(bad_pairs.len())];
                if state.meets[pair(aa, bb, state.n)] <= 1 {
                    continue;
                }
                let choices = (1..weeks)
                    .filter(|&week| state.rows[week][aa] == state.rows[week][bb])
                    .collect::<Vec<_>>();
                if !choices.is_empty() {
                    w = choices[self.rng.next(choices.len())];
                    a = if self.rng.next(2) == 0 { aa } else { bb };
                    break;
                }
            }
            let mut choice = None;
            let mut best_delta = i64::MAX;
            let begin = self.rng.next(state.n);
            for offset in 0..state.n {
                if !self.active() {
                    break 'search;
                }
                let b = (begin + offset) % state.n;
                if state.rows[w][a] == state.rows[w][b] {
                    continue;
                }
                let delta = state.delta(w, a, b);
                self.moves += 1;
                if delta < best_delta {
                    best_delta = delta;
                    choice = Some(b);
                }
            }
            let temp = 0.05 + 0.45 * (1.0 - (stale % 2000) as f64 / 2000.0);
            if let Some(b) = choice
                && (best_delta <= 0 || self.rng.unit() < (-best_delta as f64 / temp).exp())
            {
                state.apply(w, a, b);
            }
            stale += 1;
            if state.objective < local {
                local = state.objective;
                stale = 0;
            }
            if stale > 4000 {
                self.restarts += 1;
                let mut rows = self.best.lock().unwrap().1.clone();
                for row in rows.iter_mut().skip(1) {
                    if self.rng.next(4) == 0 {
                        self.rng.shuffle(row);
                    }
                }
                state = SocialState::new(rows);
                local = state.objective;
                stale = 0;
            }
        }
        self.publish(state.objective, &state.rows);
        self.snapshot(state.rows, stale, iterations, local)
    }
}
pub fn solve(r: Request) -> Result<Response, String> {
    let started = Instant::now();
    if !matches!(r.schema_version, 1 | 2)
        || r.workers == 0
        || r.workers > 128
        || r.time_limit_ms > 86_400_000
        || r.move_limit == 0
        || r.move_limit > 1_000_000_000
        || !r.instance.valid(r.workers)
    {
        return Err("unsupported discrete instance or budget".into());
    }
    if r.schema_version == 2
        && !matches!(r.instance, Instance::Car { .. } | Instance::Social { .. })
    {
        return Err("protocol 2 continuation unsupported for family".into());
    }
    if let Some(saved) = &r.continuation {
        if r.schema_version != 2 {
            return Err("continuation requires protocol 2".into());
        }
        saved.validate(&r.instance, r.workers)?;
    }
    let objective = r.instance.score(&r.solution)?;
    let best = Arc::new(Mutex::new((objective, r.solution.clone())));
    let stop = Arc::new(AtomicBool::new(objective == r.instance.lower_bound()));
    let deadline = started + Duration::from_millis(r.time_limit_ms);
    let tie_updates = Arc::new(AtomicU64::new(0));
    let counts = std::thread::scope(|scope| {
        let mut handles = Vec::new();
        for worker in 0..r.workers {
            let instance = &r.instance;
            let best = best.clone();
            let stop = stop.clone();
            let tie_updates = tie_updates.clone();
            let mut initial = r.solution.clone();
            let mut rng = Rng(r
                .seed
                .wrapping_add((worker as u64 + 1).wrapping_mul(0x9e3779b97f4a7c15))
                .max(1));
            let mut resume = r.continuation.as_ref().map(|c| c.workers[worker].clone());
            if let Some(saved) = resume.as_mut() {
                // Feed a better bank/master incumbent to one intensifying worker.
                if worker == 0 && objective < saved.local_best {
                    saved.solution = r.solution.clone();
                    saved.local_best = objective;
                    saved.stale = 0;
                }
                initial = saved.solution.clone();
                rng = Rng(saved.rng_state);
            }
            if worker > 0 && resume.is_none() {
                match instance {
                    Instance::Car { .. } => rng.shuffle(&mut initial[0]),
                    Instance::Social { .. } => {
                        for row in initial.iter_mut().skip(1) {
                            rng.shuffle(row);
                        }
                    }
                    _ => {}
                }
            }
            handles.push(scope.spawn(move || {
                let mut search = Search {
                    instance,
                    best,
                    stop,
                    tie_updates,
                    deadline,
                    limit: r.move_limit,
                    rng,
                    moves: 0,
                    restarts: 0,
                };
                let continuation = match instance {
                    Instance::Flp { distance, p } => {
                        search.flp(initial.remove(0), distance, *p);
                        None
                    }
                    Instance::Car {
                        options,
                        limits,
                        windows,
                        ..
                    } => Some(search.car(
                        initial.remove(0),
                        options,
                        limits,
                        windows,
                        resume.as_ref(),
                    )),
                    Instance::Social { .. } => Some(search.social(initial, resume.as_ref())),
                };
                (search.moves, search.restarts, continuation)
            }));
        }
        handles
            .into_iter()
            .map(|h| {
                h.join()
                    .map_err(|_| "native discrete worker failed".to_string())
            })
            .collect::<Result<Vec<_>, _>>()
    })?;
    let continuation = if r.schema_version == 2 {
        let saved = Continuation {
            schema_version: 1,
            instance: r.instance.clone(),
            workers: counts
                .iter()
                .map(|c| c.2.clone().expect("supported continuation family"))
                .collect(),
        };
        saved.validate(&r.instance, r.workers)?;
        Some(saved)
    } else {
        None
    };
    let best = best.lock().map_err(|_| "native incumbent poisoned")?;
    if r.instance.score(&best.1)? != best.0 || best.0 > objective {
        return Err("native incumbent validation failed".into());
    }
    Ok(Response {
        schema_version: r.schema_version,
        solution: best.1.clone(),
        objective: best.0,
        workers: r.workers,
        moves: counts.iter().map(|c| c.0).sum(),
        restarts: counts.iter().map(|c| c.1).sum(),
        tie_updates: tie_updates.load(Ordering::Relaxed),
        elapsed_ms: started.elapsed().as_millis(),
        proof_scope: "none",
        continuation,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn continuation_request() -> Request {
        serde_json::from_value(serde_json::json!({"schema_version":2,"instance":{"family":"car","counts":[2,2,2],"options":[[1,1,0],[0,1,1],[1,0,1]],"limits":[1,1,1],"windows":[3,3,3]},"solution":[[0,0,1,1,2,2]],"workers":1,"seed":19,"time_limit_ms":10,"move_limit":10000})).unwrap()
    }
    #[test]
    fn continuation_roundtrip_preserves_zero_time_rng_and_history() {
        let first = solve(continuation_request()).unwrap();
        let mut request = continuation_request();
        request.solution = first.solution.clone();
        request.continuation = first.continuation.clone();
        request.time_limit_ms = 0;
        let resumed = solve(request).unwrap();
        assert_eq!(
            serde_json::to_value(first.continuation).unwrap(),
            serde_json::to_value(resumed.continuation).unwrap()
        );
        assert_eq!(resumed.moves, 0);
        assert_eq!(resumed.proof_scope, "none");
    }
    #[test]
    fn continuation_rejects_corrupt_history_and_instance_binding() {
        let result = solve(continuation_request()).unwrap();
        for mode in 0..5 {
            let mut request = continuation_request();
            let mut saved = result.continuation.clone().unwrap();
            match mode {
                0 => saved.workers[0].rng_state = 0,
                1 => saved.workers[0].stale = 8001,
                2 => saved.workers[0].local_best = -1,
                3 => saved.workers.clear(),
                _ => saved.workers[0].iterations = u64::MAX,
            }
            request.continuation = Some(saved);
            assert!(solve(request).is_err());
        }
        let mut request = continuation_request();
        request.continuation = result.continuation;
        request.schema_version = 1;
        assert!(solve(request).is_err());
    }
    #[test]
    fn continuation_resumes_without_regressing_exported_best() {
        let first = solve(continuation_request()).unwrap();
        let mut request = continuation_request();
        request.solution = first.solution.clone();
        request.continuation = first.continuation;
        let resumed = solve(request).unwrap();
        assert!(resumed.objective <= first.objective);
        assert_eq!(resumed.schema_version, 2);
        assert!(resumed.continuation.is_some());
    }
    #[test]
    fn car_deltas_match_full_scores_after_repeated_swaps() {
        let options = vec![vec![0, 1], vec![1, 0], vec![1, 1]];
        let limits = vec![1, 1];
        let windows = vec![2, 3];
        let instance = Instance::Car {
            counts: vec![2, 2, 2],
            options: options.clone(),
            limits: limits.clone(),
            windows: windows.clone(),
        };
        let mut state = CarState::new(vec![0, 1, 2, 0, 1, 2], &options, &limits, &windows);
        for iteration in 0..300 {
            let a = iteration % 6;
            let b = (iteration * 7 + 3) % 6;
            let mut trial = state.sequence.clone();
            trial.swap(a, b);
            let expected = instance.score(&[trial]).unwrap();
            assert_eq!(
                state.objective + state.delta(a, b, &options, &limits, &windows),
                expected
            );
            state.apply(a, b, &options, &limits, &windows);
            assert_eq!(state.objective, expected);
        }
    }
    #[test]
    fn threshold_bitsets_match_full_scores_across_word_and_window_boundaries() {
        let mut rng = Rng(17091);
        for n in [1_usize, 2, 63, 64, 65, 130] {
            let windows = [1, 2.min(n), (n / 2).max(1), n];
            let limits = [
                0,
                windows[1] as i64,
                (windows[2] / 2) as i64,
                (n / 2) as i64,
            ];
            let options = vec![
                vec![0, 0, 1, 1],
                vec![1, 0, 0, 1],
                vec![0, 1, 1, 0],
                vec![1, 1, 0, 0],
            ];
            let sequence = (0..n).map(|i| i % 4).collect::<Vec<_>>();
            let counts = (0..4)
                .map(|c| sequence.iter().filter(|&&v| v == c).count())
                .collect();
            let instance = Instance::Car {
                counts,
                options: options.clone(),
                limits: limits.to_vec(),
                windows: windows.to_vec(),
            };
            let mut state = CarState::new(sequence, &options, &limits, &windows);
            for _ in 0..300 {
                let (a, b) = (rng.next(n), rng.next(n));
                let mut trial = state.sequence.clone();
                trial.swap(a, b);
                let expected = instance.score(&[trial]).unwrap();
                assert_eq!(
                    state.objective + state.delta(a, b, &options, &limits, &windows),
                    expected
                );
                state.apply(a, b, &options, &limits, &windows);
                let rebuilt = CarState::new(state.sequence.clone(), &options, &limits, &windows);
                assert_eq!(state.objective, expected);
                assert_eq!(state.loads, rebuilt.loads);
                assert_eq!(state.at_limit, rebuilt.at_limit);
                assert_eq!(state.over_limit, rebuilt.over_limit);
            }
        }
    }
    #[test]
    fn relocation_deltas_match_full_scores_both_directions_and_boundaries() {
        let mut rng = Rng(76531);
        for n in [1_usize, 2, 9, 65, 130] {
            let windows = [1, n, 2.min(n), (n / 2).max(1)];
            let limits = [0, (n / 2) as i64, 1, ((n / 2).max(1) / 2) as i64];
            let options = vec![vec![1, 0, 1, 0], vec![0, 1, 1, 0], vec![1, 1, 0, 1]];
            let sequence = (0..n).map(|i| i % 3).collect::<Vec<_>>();
            let counts = (0..3)
                .map(|c| sequence.iter().filter(|&&v| v == c).count())
                .collect();
            let instance = Instance::Car {
                counts,
                options: options.clone(),
                limits: limits.to_vec(),
                windows: windows.to_vec(),
            };
            let mut state = CarState::new(sequence, &options, &limits, &windows);
            for _ in 0..250 {
                let (a, b) = (rng.next(n), rng.next(n));
                let mut trial = state.sequence.clone();
                let item = trial.remove(a);
                trial.insert(b, item);
                let expected = instance.score(&[trial]).unwrap();
                assert_eq!(
                    state.objective + state.relocate_delta(a, b, &options, &limits, &windows),
                    expected
                );
                state.relocate(a, b, &options, &limits, &windows);
                assert_eq!(state.objective, expected);
            }
        }
    }
    #[test]
    fn bitset_range_counts_are_exact() {
        let mut bits = vec![0; 3];
        for i in 0..130 {
            mark(&mut bits, i, i % 3 == 0);
        }
        for lo in 0..130 {
            for hi in lo..130 {
                assert_eq!(
                    range_count(&bits, lo, hi),
                    (lo..=hi).filter(|i| i % 3 == 0).count() as i64
                );
            }
        }
        assert_eq!(range_count(&bits, 2, 1), 0);
    }
    #[test]
    fn social_deltas_match_full_scores_after_repeated_swaps() {
        let instance = Instance::Social {
            groups: 3,
            group_size: 2,
            weeks: 4,
        };
        let mut state = SocialState::new(vec![vec![0, 0, 1, 1, 2, 2]; 4]);
        for iteration in 0..300 {
            let w = iteration % 4;
            let a = iteration % 6;
            let b = (iteration * 7 + 3) % 6;
            let mut trial = state.rows.clone();
            trial[w].swap(a, b);
            let expected = instance.score(&trial).unwrap();
            assert_eq!(state.objective + state.delta(w, a, b), expected);
            state.apply(w, a, b);
            assert_eq!(state.objective, expected);
        }
    }
    #[test]
    fn zero_time_keeps_seed_and_never_claims_proof() {
        let r = solve(Request {
            continuation: None,
            schema_version: 1,
            instance: Instance::Flp {
                distance: vec![vec![0, 2], vec![2, 0]],
                p: 1,
            },
            solution: vec![vec![0]],
            workers: 2,
            seed: 0,
            time_limit_ms: 0,
            move_limit: 100,
        })
        .unwrap();
        assert_eq!(r.objective, 2);
        assert_eq!(r.solution, vec![vec![0]]);
        assert_eq!(r.proof_scope, "none");
    }
    #[test]
    fn malformed_assignments_are_rejected() {
        let instance = Instance::Car {
            counts: vec![1, 1],
            options: vec![vec![0], vec![1]],
            limits: vec![1],
            windows: vec![2],
        };
        assert!(instance.score(&[vec![0, 0]]).is_err());
        let instance = Instance::Social {
            groups: 2,
            group_size: 2,
            weeks: 1,
        };
        assert!(instance.score(&[vec![0, 0, 0, 1]]).is_err());
    }
    #[test]
    fn facility_swap_deltas_match_independent_complete_replacement_scores() {
        let mut rng = Rng(381);
        for _ in 0..20 {
            let n = 5;
            let distance = (0..n)
                .map(|_| (0..n).map(|_| rng.next(12) as i64).collect::<Vec<_>>())
                .collect::<Vec<_>>();
            for p in 1..n {
                let opened = (0..p).collect::<Vec<_>>();
                let instance = Instance::Flp {
                    distance: distance.clone(),
                    p,
                };
                let original = instance.score(std::slice::from_ref(&opened)).unwrap();
                let mut owner = vec![0; n];
                let mut first = vec![0; n];
                let mut second = vec![i64::MAX / 4; n];
                for i in 0..n {
                    owner[i] = (0..p).min_by_key(|&j| distance[i][opened[j]]).unwrap();
                    first[i] = distance[i][opened[owner[i]]];
                    second[i] = (0..p)
                        .filter(|&j| j != owner[i])
                        .map(|j| distance[i][opened[j]])
                        .min()
                        .unwrap_or(i64::MAX / 4);
                }
                for h in p..n {
                    let deltas = flp_deltas(&distance, &owner, &first, &second, p, h);
                    for j in 0..p {
                        let mut trial = opened.clone();
                        trial[j] = h;
                        assert_eq!(original + deltas[j], instance.score(&[trial]).unwrap());
                    }
                }
            }
        }
    }
    #[test]
    fn equal_score_diversity_preserves_validity_and_objective() {
        let instance = Instance::Car {
            counts: vec![1, 1],
            options: vec![vec![1], vec![1]],
            limits: vec![0],
            windows: vec![1],
        };
        let best = Arc::new(Mutex::new((2, vec![vec![0, 1]])));
        let ties = Arc::new(AtomicU64::new(0));
        let search = Search {
            instance: &instance,
            best: best.clone(),
            stop: Arc::new(AtomicBool::new(false)),
            tie_updates: ties.clone(),
            deadline: Instant::now() + Duration::from_secs(1),
            limit: 1000,
            rng: Rng(2),
            moves: 97,
            restarts: 0,
        };
        search.publish_row(2, &[1, 0]);
        let current = best.lock().unwrap();
        assert_eq!(current.1, vec![vec![1, 0]]);
        assert_eq!(instance.score(&current.1).unwrap(), current.0);
        assert_eq!(ties.load(Ordering::Relaxed), 1);
    }
}
