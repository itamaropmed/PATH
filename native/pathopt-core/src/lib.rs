//! Versioned, bounded, exact-integer bank selection. No original-problem proof.
pub mod flow;
pub mod packing;
pub mod project;
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::time::{Duration, Instant};

#[derive(Debug, Deserialize, Clone)]
#[serde(deny_unknown_fields)]
pub struct Candidate {
    pub id: String,
    pub partition: usize,
    pub scores: Vec<i64>,
    pub usage: Vec<u64>,
}
#[derive(Debug, Deserialize, Clone)]
#[serde(deny_unknown_fields)]
pub struct Bound {
    pub minimum: u64,
    pub maximum: u64,
}
#[derive(Debug, Deserialize, Clone)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub schema_version: u32,
    pub partitions: usize,
    pub candidates: Vec<Candidate>,
    pub bounds: Vec<Bound>,
    pub conflicts: Vec<[usize; 2]>,
    pub warm_start: Vec<usize>,
    pub time_limit_ms: u64,
    pub node_limit: u64,
}
#[derive(Debug, Serialize)]
pub struct Response {
    pub schema_version: u32,
    pub selected: Vec<usize>,
    pub scores: Vec<i64>,
    pub status: &'static str,
    pub proof_scope: &'static str,
    pub nodes: u64,
    pub elapsed_ms: u128,
}

pub fn solve(r: Request) -> Result<Response, String> {
    let start = Instant::now();
    if r.schema_version != 1 || r.partitions == 0 || r.partitions > 100_000 {
        return Err("unsupported schema or partition count".into());
    }
    if r.time_limit_ms > 86_400_000 || r.node_limit == 0 {
        return Err("invalid search limits".into());
    }
    if r.bounds.iter().any(|b| b.minimum > b.maximum) {
        return Err("invalid resource/coverage bounds".into());
    }
    let phases = r.candidates.first().map_or(1, |c| c.scores.len());
    if phases == 0 || phases > 64 {
        return Err("invalid objective dimensions".into());
    }
    let mut ids = HashSet::new();
    let mut groups = vec![vec![]; r.partitions];
    let mut magnitudes = vec![0_u64; phases];
    for (i, c) in r.candidates.iter().enumerate() {
        if c.id.is_empty()
            || !ids.insert(&c.id)
            || c.partition >= r.partitions
            || c.scores.len() != phases
            || c.usage.len() != r.bounds.len()
        {
            return Err("invalid or duplicate candidate".into());
        }
        for (p, score) in c.scores.iter().enumerate() {
            magnitudes[p] = magnitudes[p].max(score.unsigned_abs());
        }
        groups[c.partition].push(i);
    }
    // Conservative numeric envelope: every accumulated score fits signed i64.
    if magnitudes
        .iter()
        .any(|n| (*n as u128) * (r.partitions as u128) > i64::MAX as u128)
    {
        return Err("objective overflow envelope exceeded".into());
    }
    let mut conflicts = vec![vec![]; r.candidates.len()];
    for [a, b] in &r.conflicts {
        if *a >= conflicts.len() || *b >= conflicts.len() || a == b {
            return Err("invalid conflict indices".into());
        }
        conflicts[*a].push(*b);
        conflicts[*b].push(*a);
    }
    let feasible = |selection: &[usize]| -> bool {
        if selection.len() != r.partitions {
            return false;
        }
        let mut partitions = HashSet::new();
        let mut active = HashSet::new();
        let mut usage = vec![0_u64; r.bounds.len()];
        for &i in selection {
            let Some(c) = r.candidates.get(i) else {
                return false;
            };
            if !partitions.insert(c.partition) || !active.insert(i) {
                return false;
            }
            for (a, b) in usage.iter_mut().zip(&c.usage) {
                let Some(sum) = a.checked_add(*b) else {
                    return false;
                };
                *a = sum;
            }
        }
        usage
            .iter()
            .zip(&r.bounds)
            .all(|(n, b)| b.minimum <= *n && *n <= b.maximum)
            && selection
                .iter()
                .all(|&i| conflicts[i].iter().all(|j| !active.contains(j)))
    };
    if !r.warm_start.is_empty() && !feasible(&r.warm_start) {
        return Err("invalid warm start".into());
    }
    let score_of = |selection: &[usize]| -> Vec<i64> {
        let mut out = vec![0_i64; phases];
        for &i in selection {
            for (a, b) in out.iter_mut().zip(&r.candidates[i].scores) {
                *a += b;
            }
        }
        out
    };
    let mut best = r.warm_start.clone();
    let mut best_score = if best.is_empty() {
        None
    } else {
        Some(score_of(&best))
    };
    groups.sort_by_key(|g| g.len());
    for g in &mut groups {
        g.sort_by(|&a, &b| {
            r.candidates[b]
                .scores
                .cmp(&r.candidates[a].scores)
                .then_with(|| a.cmp(&b))
        });
    }
    let missing = groups.iter().any(|g| g.is_empty());
    let mut upper = vec![vec![0_i64; phases]; r.partitions + 1];
    if !missing {
        for d in (0..r.partitions).rev() {
            let tail = upper[d + 1].clone();
            for (p, value) in upper[d].iter_mut().enumerate() {
                *value = tail[p]
                    + groups[d]
                        .iter()
                        .map(|&i| r.candidates[i].scores[p])
                        .max()
                        .unwrap();
            }
        }
    }
    let mut next = vec![0_usize; r.partitions];
    let mut choice = vec![0_usize; r.partitions];
    let mut active = vec![false; r.candidates.len()];
    let mut usage = vec![0_u64; r.bounds.len()];
    let mut score = vec![0_i64; phases];
    let mut depth = 0;
    let mut nodes = 0;
    let mut complete = missing;
    loop {
        if missing {
            break;
        }
        if start.elapsed() >= Duration::from_millis(r.time_limit_ms) || nodes >= r.node_limit {
            break;
        }
        if depth == r.partitions || next[depth] == groups[depth].len() {
            if depth == r.partitions
                && usage.iter().zip(&r.bounds).all(|(n, b)| *n >= b.minimum)
                && best_score.as_ref().is_none_or(|s| score > *s)
            {
                best = choice.clone();
                best_score = Some(score.clone());
            }
            if depth == 0 {
                complete = true;
                break;
            }
            if depth < r.partitions {
                next[depth] = 0;
            }
            depth -= 1;
            let i = choice[depth];
            active[i] = false;
            for (a, b) in usage.iter_mut().zip(&r.candidates[i].usage) {
                *a -= b;
            }
            for (a, b) in score.iter_mut().zip(&r.candidates[i].scores) {
                *a -= b;
            }
            continue;
        }
        let i = groups[depth][next[depth]];
        next[depth] += 1;
        nodes += 1;
        let c = &r.candidates[i];
        if conflicts[i].iter().any(|&j| active[j]) {
            continue;
        }
        if usage
            .iter()
            .zip(&c.usage)
            .zip(&r.bounds)
            .any(|((a, b), limit)| a.checked_add(*b).is_none_or(|sum| sum > limit.maximum))
        {
            continue;
        }
        let optimistic: Vec<i64> = score
            .iter()
            .zip(&c.scores)
            .zip(&upper[depth + 1])
            .map(|((a, b), u)| a + b + u)
            .collect();
        if best_score.as_ref().is_some_and(|s| optimistic <= *s) {
            continue;
        }
        for (a, b) in usage.iter_mut().zip(&c.usage) {
            *a += b;
        }
        for (a, b) in score.iter_mut().zip(&c.scores) {
            *a += b;
        }
        choice[depth] = i;
        active[i] = true;
        depth += 1;
        if depth < r.partitions {
            next[depth] = 0;
        }
    }
    best.sort_by_key(|&i| r.candidates[i].partition);
    Ok(Response {
        schema_version: 1,
        status: if complete {
            if best_score.is_some() {
                "OPTIMAL"
            } else {
                "INFEASIBLE_RESTRICTED_BANK"
            }
        } else if best_score.is_some() {
            "FEASIBLE"
        } else {
            "UNKNOWN"
        },
        proof_scope: if complete && best_score.is_some() {
            "bank"
        } else {
            "none"
        },
        selected: best,
        scores: best_score.unwrap_or_default(),
        nodes,
        elapsed_ms: start.elapsed().as_millis(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn request() -> Request {
        serde_json::from_str(r#"{"schema_version":1,"partitions":2,"candidates":[{"id":"a","partition":0,"scores":[4],"usage":[1]},{"id":"b","partition":0,"scores":[0],"usage":[0]},{"id":"c","partition":1,"scores":[3],"usage":[1]},{"id":"d","partition":1,"scores":[0],"usage":[0]}],"bounds":[{"minimum":0,"maximum":1}],"conflicts":[],"warm_start":[],"time_limit_ms":1000,"node_limit":10000}"#).unwrap()
    }
    #[test]
    fn capacity_optimum() {
        let s = solve(request()).unwrap();
        assert_eq!(s.scores, vec![4]);
        assert_eq!(s.proof_scope, "bank");
    }
    #[test]
    fn timeout_keeps_warm() {
        let mut r = request();
        r.time_limit_ms = 0;
        r.warm_start = vec![0, 3];
        let s = solve(r).unwrap();
        assert_eq!(s.status, "FEASIBLE");
        assert_eq!(s.scores, vec![4]);
    }
    #[test]
    fn reject_invalid_warm() {
        let mut r = request();
        r.warm_start = vec![0, 2];
        assert!(solve(r).is_err());
    }
    #[test]
    fn reject_overflow() {
        let mut r = request();
        r.candidates[0].scores = vec![i64::MAX];
        assert!(solve(r).is_err());
    }
    #[test]
    fn minimum_and_conflict() {
        let mut r = request();
        r.bounds[0].minimum = 1;
        r.conflicts = vec![[0, 3], [0, 2]];
        let s = solve(r).unwrap();
        assert_eq!(s.scores, vec![3]);
    }
    #[test]
    fn unknown_fields_rejected() {
        assert!(serde_json::from_str::<Request>(r#"{"schema_version":1,"secret":3}"#).is_err());
    }
}
