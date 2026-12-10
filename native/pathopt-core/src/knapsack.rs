//! Exact single-capacity integer knapsack with rational dual fixing and bounded search.
use serde::{Deserialize, Serialize};
use std::time::{Duration, Instant};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub schema_version: u32,
    pub weights: Vec<u64>,
    pub values: Vec<u64>,
    pub capacity: u64,
    pub selected: Vec<usize>,
    pub time_limit_ms: u64,
}
#[derive(Serialize)]
pub struct Response {
    pub schema_version: u32,
    pub selected: Vec<usize>,
    pub objective: u64,
    pub upper_bound: u64,
    pub complete: bool,
    pub algorithm: &'static str,
    pub fixed_items: usize,
    pub search_nodes: u64,
}
#[derive(Clone)]
struct Item {
    id: usize,
    w: u64,
    v: u64,
}
fn evaluate(r: &Request, selected: &[usize]) -> Result<u64, String> {
    let mut seen = vec![false; r.weights.len()];
    let (mut weight, mut value) = (0_u64, 0_u64);
    for &i in selected {
        if i >= seen.len() || seen[i] {
            return Err("invalid selected item".into());
        }
        seen[i] = true;
        weight = weight.checked_add(r.weights[i]).ok_or("weight overflow")?;
        value = value.checked_add(r.values[i]).ok_or("value overflow")?;
    }
    if weight > r.capacity {
        return Err("capacity violation".into());
    }
    Ok(value)
}
fn gcd(mut a: u64, mut b: u64) -> u64 {
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a
}
fn bound(
    items: &[Item],
    start: usize,
    mut room: u64,
    profit: u64,
    deadline: Instant,
) -> Option<u64> {
    let mut value = profit;
    for (k, item) in items.iter().enumerate().skip(start) {
        if k % 1024 == 0 && Instant::now() >= deadline {
            return None;
        }
        if item.w <= room {
            room -= item.w;
            value += item.v;
        } else {
            value += ((item.v as u128 * room as u128) / item.w as u128) as u64;
            break;
        }
    }
    Some(value)
}
struct Frame {
    i: usize,
    w: u64,
    p: u64,
    stage: u8,
}
pub fn solve(r: Request) -> Result<Response, String> {
    let deadline = Instant::now() + Duration::from_millis(r.time_limit_ms.min(86_400_000));
    let n = r.weights.len();
    if r.schema_version != 1
        || n > 100_000
        || r.values.len() != n
        || r.capacity > 1 << 50
        || r.time_limit_ms > 86_400_000
        || r.weights.iter().any(|&w| w > 1 << 50)
        || r.values
            .iter()
            .try_fold(0_u64, |a, &v| a.checked_add(v))
            .is_none_or(|v| v > 1 << 50)
    {
        return Err("unsupported dimensions or integer envelope".into());
    }
    let mut best = evaluate(&r, &r.selected)?;
    let mut chosen = r.selected.clone();
    let mut items: Vec<_> = (0..n)
        .filter(|&i| r.weights[i] > 0 && r.weights[i] <= r.capacity && r.values[i] > 0)
        .map(|i| Item {
            id: i,
            w: r.weights[i],
            v: r.values[i],
        })
        .collect();
    items.sort_unstable_by(|a, b| {
        (b.v as u128 * a.w as u128)
            .cmp(&(a.v as u128 * b.w as u128))
            .then(a.id.cmp(&b.id))
    });
    let zero: Vec<_> = (0..n)
        .filter(|&i| r.weights[i] == 0 && r.values[i] > 0)
        .collect();
    let base: u64 = zero.iter().map(|&i| r.values[i]).sum();
    let mut greedy = zero.clone();
    let mut room = r.capacity;
    let mut greedy_value = base;
    for item in &items {
        if item.w <= room {
            room -= item.w;
            greedy.push(item.id);
            greedy_value += item.v;
        }
    }
    if greedy_value > best {
        best = greedy_value;
        chosen = greedy;
    }
    // Fractional relaxation's break item supplies a rational resource price.
    let mut remaining = r.capacity;
    let mut split = None;
    for item in &items {
        if item.w <= remaining {
            remaining -= item.w;
        } else {
            split = Some(item.clone());
            break;
        }
    }
    let mut fixed = zero;
    let mut fixed_value = base;
    let mut fixed_weight = 0;
    let upper;
    let original_count = items.len();
    if let Some(price) = split {
        let den = price.w as u128;
        let num = price.v as u128;
        let dual = num * r.capacity as u128
            + base as u128 * den
            + items
                .iter()
                .map(|a| (a.v as u128 * den).saturating_sub(num * a.w as u128))
                .sum::<u128>();
        upper = (dual / den) as u64;
        if upper > best {
            let target = (best as u128 + 1) * den;
            items.retain(|a| {
                let positive = a.v as u128 * den >= num * a.w as u128;
                let loss = (a.v as u128 * den).abs_diff(num * a.w as u128);
                // Every strictly improving solution must respect this fixing.
                if dual.saturating_sub(loss) < target {
                    if positive {
                        fixed.push(a.id);
                        fixed_weight += a.w;
                        fixed_value += a.v;
                    }
                    false
                } else {
                    true
                }
            });
        }
    } else {
        upper = base + items.iter().map(|a| a.v).sum::<u64>();
    }
    let mut out = Response {
        schema_version: 1,
        selected: chosen,
        objective: best,
        upper_bound: upper,
        complete: upper == best,
        algorithm: "fractional_bound",
        fixed_items: original_count - items.len(),
        search_nodes: 0,
    };
    if out.complete || Instant::now() >= deadline {
        return Ok(out);
    }
    let cap = r
        .capacity
        .checked_sub(fixed_weight)
        .ok_or("invalid dual fixing")?;
    let divisor = items.iter().fold(0, |g, a| gcd(g, a.w)).max(1);
    let dimension = (cap / divisor) as usize;
    let cells = items.len().checked_mul(dimension.saturating_add(1));
    if dimension <= 4_000_000 && cells.is_some_and(|v| v <= 128_000_000) {
        out.algorithm = "capacity_dp";
        let width = dimension + 1;
        let mut dp = vec![0_u64; width];
        let mut bits = vec![0_u64; cells.unwrap().div_ceil(64)];
        let mut processed = 0;
        let mut complete = true;
        'outer: for (i, a) in items.iter().enumerate() {
            let w = (a.w / divisor) as usize;
            for c in (w..=dimension).rev() {
                if c % 1024 == 0 && Instant::now() >= deadline {
                    complete = false;
                    processed = i + 1;
                    break 'outer;
                }
                let value = dp[c - w] + a.v;
                if value > dp[c] {
                    dp[c] = value;
                    let bit = i * width + c;
                    bits[bit / 64] |= 1 << (bit % 64);
                }
            }
            processed = i + 1;
        }
        let value = fixed_value + dp[dimension];
        if value > best {
            let mut selected = fixed.clone();
            let mut c = dimension;
            for i in (0..processed).rev() {
                let bit = i * width + c;
                if bits[bit / 64] & (1 << (bit % 64)) != 0 {
                    selected.push(items[i].id);
                    c -= (items[i].w / divisor) as usize;
                }
            }
            if evaluate(&r, &selected)? != value {
                return Err("DP reconstruction mismatch".into());
            }
            best = value;
            out.selected = selected;
        }
        out.complete = complete;
    } else {
        out.algorithm = "dual_core_branch_bound";
        let mut take = vec![false; items.len()];
        let mut stack = vec![Frame {
            i: 0,
            w: 0,
            p: fixed_value,
            stage: 0,
        }];
        while !stack.is_empty() {
            if Instant::now() >= deadline {
                break;
            }
            let k = stack.len() - 1;
            let i = stack[k].i;
            if stack[k].stage == 0 {
                out.search_nodes += 1;
                if stack[k].p > best {
                    best = stack[k].p;
                    out.selected = fixed
                        .iter()
                        .copied()
                        .chain((0..i).filter(|&j| take[j]).map(|j| items[j].id))
                        .collect();
                }
                let Some(ub) = bound(&items, i, cap - stack[k].w, stack[k].p, deadline) else {
                    break;
                };
                if i == items.len() || ub <= best {
                    stack.pop();
                    continue;
                }
                stack[k].stage = 1;
                if items[i].w <= cap - stack[k].w {
                    take[i] = true;
                    let (w, p) = (stack[k].w + items[i].w, stack[k].p + items[i].v);
                    stack.push(Frame {
                        i: i + 1,
                        w,
                        p,
                        stage: 0,
                    });
                }
            } else if stack[k].stage == 1 {
                stack[k].stage = 2;
                take[i] = false;
                let (w, p) = (stack[k].w, stack[k].p);
                stack.push(Frame {
                    i: i + 1,
                    w,
                    p,
                    stage: 0,
                });
            } else {
                stack.pop();
            }
        }
        out.complete = stack.is_empty();
    }
    out.objective = best;
    if out.complete {
        out.upper_bound = best;
    }
    if evaluate(&r, &out.selected)? != best {
        return Err("final objective mismatch".into());
    }
    Ok(out)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn dual_fixing_and_dp_match_exhaustive_original_problem() {
        let mut seed = 903_u64;
        for _ in 0..160 {
            let mut next = |m: u64| {
                seed ^= seed << 13;
                seed ^= seed >> 7;
                seed ^= seed << 17;
                seed % m
            };
            let n = 9;
            let weights = (0..n).map(|_| next(17)).collect::<Vec<_>>();
            let values = (0..n).map(|_| next(25)).collect::<Vec<_>>();
            let cap = next(45);
            let optimum = (0..1 << n)
                .filter_map(|mask| {
                    let w: u64 = (0..n)
                        .filter(|i| mask & (1 << i) != 0)
                        .map(|i| weights[i])
                        .sum();
                    (w <= cap).then(|| {
                        (0..n)
                            .filter(|i| mask & (1 << i) != 0)
                            .map(|i| values[i])
                            .sum::<u64>()
                    })
                })
                .max()
                .unwrap();
            let out = solve(Request {
                schema_version: 1,
                weights,
                values,
                capacity: cap,
                selected: vec![],
                time_limit_ms: 200,
            })
            .unwrap();
            assert!(out.complete);
            assert_eq!(out.objective, optimum);
            assert_eq!(out.upper_bound, optimum);
        }
    }
    #[test]
    fn branch_bound_explores_both_branches_after_greedy_fails() {
        let out = solve(Request {
            schema_version: 1,
            weights: vec![6_000_001, 5_000_001, 5_000_001],
            values: vec![10, 8, 8],
            capacity: 10_000_002,
            selected: vec![],
            time_limit_ms: 200,
        })
        .unwrap();
        assert_eq!(out.algorithm, "dual_core_branch_bound");
        assert!(out.complete);
        assert_eq!(out.objective, 16);
    }
    #[test]
    fn scaled_random_problems_and_timeout_bounds_match_exhaustive() {
        let mut seed = 807_u64;
        for _ in 0..32 {
            let mut next = |m: u64| {
                seed ^= seed << 13;
                seed ^= seed >> 7;
                seed ^= seed << 17;
                seed % m
            };
            let n = 8;
            let weights = (0..n)
                .map(|_| (5 + next(20)) * 1_000_003 + next(3))
                .collect::<Vec<_>>();
            let values = (0..n).map(|_| 1 + next(30)).collect::<Vec<_>>();
            let cap = (10 + next(65)) * 1_000_003;
            let optimum = (0..1 << n)
                .filter_map(|mask| {
                    let w: u64 = (0..n)
                        .filter(|i| mask & (1 << i) != 0)
                        .map(|i| weights[i])
                        .sum();
                    (w <= cap).then(|| {
                        (0..n)
                            .filter(|i| mask & (1 << i) != 0)
                            .map(|i| values[i])
                            .sum::<u64>()
                    })
                })
                .max()
                .unwrap();
            for ms in [0, 200] {
                let out = solve(Request {
                    schema_version: 1,
                    weights: weights.clone(),
                    values: values.clone(),
                    capacity: cap,
                    selected: vec![],
                    time_limit_ms: ms,
                })
                .unwrap();
                assert!(out.objective <= optimum && out.upper_bound >= optimum);
                if ms > 0 {
                    assert!(out.complete);
                    assert_eq!(out.objective, optimum);
                }
            }
        }
    }
    #[test]
    fn large_weights_branch_bound_and_empty_zero_weight_cases() {
        let r = Request {
            schema_version: 1,
            weights: vec![5_000_001, 7_000_003, 11_000_003],
            values: vec![10, 13, 19],
            capacity: 12_000_004,
            selected: vec![],
            time_limit_ms: 100,
        };
        let out = solve(r).unwrap();
        assert!(out.complete);
        assert_eq!(out.objective, 23);
        for ms in [0, 100] {
            let out = solve(Request {
                schema_version: 1,
                weights: vec![0, 0, 10],
                values: vec![2, 3, 9],
                capacity: 0,
                selected: vec![],
                time_limit_ms: ms,
            })
            .unwrap();
            assert_eq!(out.objective, 5);
            assert!(out.complete);
        }
    }
}
