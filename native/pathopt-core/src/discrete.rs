//! Structured discrete search: exact local deltas, bounded diversification, shared incumbents.
use serde::{Deserialize, Serialize};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[derive(Clone, Deserialize)]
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
struct CarState {
    sequence: Vec<usize>,
    loads: Vec<Vec<i64>>,
    objective: i64,
}
impl CarState {
    fn new(sequence: Vec<usize>, options: &[Vec<i64>], limits: &[i64], windows: &[usize]) -> Self {
        let loads = windows
            .iter()
            .enumerate()
            .map(|(o, &q)| {
                sequence
                    .windows(q)
                    .map(|r| r.iter().map(|&c| options[c][o]).sum())
                    .collect::<Vec<_>>()
            })
            .collect::<Vec<_>>();
        let objective = loads
            .iter()
            .zip(limits)
            .map(|(r, p)| r.iter().map(|v| (v - p).max(0)).sum::<i64>())
            .sum();
        Self {
            sequence,
            loads,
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
        limits: &[i64],
        windows: &[usize],
    ) -> i64 {
        let mut delta = 0;
        for (o, (&p, &q)) in limits.iter().zip(windows).enumerate() {
            let d = options[self.sequence[b]][o] - options[self.sequence[a]][o];
            if d == 0 {
                continue;
            }
            for s in Self::affected(a, b, self.sequence.len(), q) {
                let change = d * (i64::from(s <= a && a < s + q) - i64::from(s <= b && b < s + q));
                let old = self.loads[o][s];
                delta += (old + change - p).max(0) - (old - p).max(0);
            }
        }
        delta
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
                self.loads[o][s] +=
                    d * (i64::from(s <= a && a < s + q) - i64::from(s <= b && b < s + q));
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
    ) {
        let mut state = CarState::new(sequence, options, limits, windows);
        let n = state.sequence.len();
        let mut stale = 0_u64;
        let mut local = state.objective;
        let mut bad_windows = Vec::<(usize, usize)>::new();
        let mut iterations = 0_u64;
        if n < 2 {
            return;
        }
        while self.active() {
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
                    return;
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
                    choice = Some(b);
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
            if let Some(b) = choice
                && (best_delta <= 0 || self.rng.unit() < (-best_delta as f64 / temp).exp())
            {
                state.apply(a, b, options, limits, windows);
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
    }
    fn social(&mut self, rows: Vec<Vec<usize>>) {
        let mut state = SocialState::new(rows);
        let weeks = state.rows.len();
        let mut stale = 0_u64;
        let mut local = state.objective;
        let mut bad_pairs = Vec::<(usize, usize)>::new();
        let mut iterations = 0_u64;
        if weeks < 2 || state.n < 2 {
            return;
        }
        while self.active() {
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
                    return;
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
    }
}
pub fn solve(r: Request) -> Result<Response, String> {
    let started = Instant::now();
    if r.schema_version != 1
        || r.workers == 0
        || r.workers > 128
        || r.time_limit_ms > 86_400_000
        || r.move_limit == 0
        || r.move_limit > 1_000_000_000
        || !r.instance.valid(r.workers)
    {
        return Err("unsupported discrete instance or budget".into());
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
            if worker > 0 {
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
                match instance {
                    Instance::Flp { distance, p } => search.flp(initial.remove(0), distance, *p),
                    Instance::Car {
                        options,
                        limits,
                        windows,
                        ..
                    } => search.car(initial.remove(0), options, limits, windows),
                    Instance::Social { .. } => search.social(initial),
                }
                (search.moves, search.restarts)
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
    let best = best.lock().map_err(|_| "native incumbent poisoned")?;
    if r.instance.score(&best.1)? != best.0 || best.0 > objective {
        return Err("native incumbent validation failed".into());
    }
    Ok(Response {
        schema_version: 1,
        solution: best.1.clone(),
        objective: best.0,
        workers: r.workers,
        moves: counts.iter().map(|c| c.0).sum(),
        restarts: counts.iter().map(|c| c.1).sum(),
        tie_updates: tie_updates.load(Ordering::Relaxed),
        elapsed_ms: started.elapsed().as_millis(),
        proof_scope: "none",
    })
}

#[cfg(test)]
mod tests {
    use super::*;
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
