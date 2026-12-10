//! Versioned, bounded, exact-integer bank selection. No original-problem proof.
pub mod discrete;
pub mod flow;
pub mod jobshop;
pub mod knapsack;
pub mod maxcut;
pub mod packing;
pub mod project;
pub mod routing;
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
    pub resource_bound_prunes: u64,
    pub bounded_resource_rows: usize,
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
    // A domain-independent bound: every remaining partition contributes exactly one candidate.
    // Keep at most 64 resource rows and 1M u128 cells per table (32 MiB combined).
    // Unselected rows retain their full original feasibility checks below.
    let limit = Duration::from_millis(r.time_limit_ms);
    let mut resource_rows: Vec<usize> = if missing || start.elapsed() >= limit {
        vec![]
    } else {
        r.bounds
            .iter()
            .enumerate()
            .filter(|(_, b)| b.minimum > 0 || b.maximum < u64::MAX)
            .map(|(i, _)| i)
            .collect()
    };
    resource_rows.sort_by_key(|&i| std::cmp::Reverse(r.bounds[i].minimum > 0));
    resource_rows.truncate(64.min(1_000_000 / (r.partitions + 1)));
    let width = resource_rows.len();
    let mut remaining_min = vec![0u128; (r.partitions + 1) * width];
    let mut remaining_max = vec![0u128; (r.partitions + 1) * width];
    let mut bounds_ready = true;
    'build_bounds: for d in (0..r.partitions).rev() {
        for (j, &row) in resource_rows.iter().enumerate() {
            let (mut low, mut high) = (u64::MAX, 0u64);
            for (visited, &candidate) in groups[d].iter().enumerate() {
                if visited.is_multiple_of(1024) && start.elapsed() >= limit {
                    bounds_ready = false;
                    break 'build_bounds;
                }
                let value = r.candidates[candidate].usage[row];
                low = low.min(value);
                high = high.max(value);
            }
            remaining_min[d * width + j] = remaining_min[(d + 1) * width + j] + low as u128;
            remaining_max[d * width + j] = remaining_max[(d + 1) * width + j] + high as u128;
        }
    }
    if !bounds_ready {
        // An unfinished bound is not a proof. Fall back to the unchanged exact search/warm incumbent.
        resource_rows.clear();
    }
    let resource_infeasible = resource_rows.iter().enumerate().any(|(j, &row)| {
        remaining_min[j] > r.bounds[row].maximum as u128
            || remaining_max[j] < r.bounds[row].minimum as u128
    });
    let mut resource_bound_prunes = u64::from(resource_infeasible);
    let mut next = vec![0_usize; r.partitions];
    let mut choice = vec![0_usize; r.partitions];
    let mut active = vec![false; r.candidates.len()];
    let mut usage = vec![0_u64; r.bounds.len()];
    let mut score = vec![0_i64; phases];
    let mut depth = 0;
    let mut nodes = 0;
    let mut complete = missing || resource_infeasible;
    loop {
        if missing || resource_infeasible {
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
        if resource_rows.iter().enumerate().any(|(j, &row)| {
            let used = usage[row] as u128 + c.usage[row] as u128;
            used + remaining_min[(depth + 1) * width + j] > r.bounds[row].maximum as u128
                || used + remaining_max[(depth + 1) * width + j] < r.bounds[row].minimum as u128
        }) {
            resource_bound_prunes += 1;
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
        resource_bound_prunes,
        bounded_resource_rows: resource_rows.len(),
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
    fn remaining_coverage_prunes_dead_branches_within_small_node_budget() {
        let n = 20;
        let mut r = request();
        r.partitions = n;
        r.candidates = (0..n)
            .flat_map(|partition| {
                [
                    Candidate {
                        id: format!("zero:{partition}"),
                        partition,
                        scores: vec![2],
                        usage: vec![0],
                    },
                    Candidate {
                        id: format!("one:{partition}"),
                        partition,
                        scores: vec![1],
                        usage: vec![1],
                    },
                ]
            })
            .collect();
        r.bounds = vec![Bound {
            minimum: n as u64,
            maximum: n as u64,
        }];
        r.node_limit = 100;
        let result = solve(r).unwrap();
        assert_eq!(result.status, "OPTIMAL");
        assert_eq!(result.scores, vec![20]);
        assert!(result.nodes < 60);
        assert!(result.resource_bound_prunes >= 20);
    }

    #[test]
    fn required_resource_load_can_prove_restricted_bank_infeasible() {
        let mut r = request();
        for c in &mut r.candidates {
            c.usage = vec![1];
        }
        r.bounds[0].maximum = 1;
        let result = solve(r).unwrap();
        assert_eq!(result.status, "INFEASIBLE_RESTRICTED_BANK");
        assert_eq!(result.nodes, 0);
        assert_eq!(result.proof_scope, "none");
    }

    #[test]
    fn resource_bound_aggregation_does_not_overflow_u64() {
        let mut r = request();
        for c in &mut r.candidates {
            c.usage = vec![u64::MAX];
        }
        r.bounds[0].maximum = u64::MAX;
        let result = solve(r).unwrap();
        // u64::MAX row is not indexed, but exact checked-add feasibility must still reject overflow.
        assert_eq!(result.status, "INFEASIBLE_RESTRICTED_BANK");
        let mut r = request();
        for c in &mut r.candidates {
            c.usage = vec![u64::MAX];
        }
        r.bounds[0].minimum = u64::MAX;
        r.bounds[0].maximum = u64::MAX;
        let result = solve(r).unwrap();
        assert_eq!(result.status, "INFEASIBLE_RESTRICTED_BANK");
        assert_eq!(result.nodes, 0);
    }

    #[test]
    fn unknown_fields_rejected() {
        assert!(serde_json::from_str::<Request>(r#"{"schema_version":1,"secret":3}"#).is_err());
    }
}
