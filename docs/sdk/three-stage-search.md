# Improving PATH's three optimization stages

The BL/Reuth architecture remains the reference: generate/scoring of paths, construct the conflict model,
then select a globally compatible set. For richer domains the last stage is generalized constrained bank
selection: coverage, capacity greater than one, group participation and non-additive costs must not be
silently reduced to pairwise MWIS. The same semantic model must validate every selected solution.

## Implemented: feedback from assembled solutions

The former portfolio rewards valid novel candidates. That remains the default. The new opt-in policy rewards
candidate origins only when the engine accepts an independently validated improved complete solution:

```python
from pathopt import PluginSpec, SolveConfig

config = SolveConfig(
    time_limit_s=60,
    alpha=1000,
    generators=(PluginSpec(name="portfolio", parameters={
        "reward_mode": "incumbent",
        "strategies": [
            {"name": "cpsat_lns"},
            {"name": "sa"},
            {"name": "tabu"},
        ],
    }),),
)
```

Choose only generators supported by the domain adapter's operators/backend encodings. Custom generators use
the same interface; adding an algorithm still requires no closed whitelist or SDK modification.

The engine emits immutable `IncumbentFeedback` metadata after complete-solution evaluation, validation and
bank admission. It covers direct `SolutionProposal` improvements, checkpointed bank solves and asynchronous
master results. Observers receive candidate IDs and maximization-oriented objective-phase values, not mutable
candidate/report objects. Observer failures preserve the last independently validated incumbent and produce
an error result without an optimality claim. Observer hooks are cooperative and their cost is charged to the run.

The portfolio remembers the first producer of each new candidate in a bounded history. It splits one unit of
credit across strategies owning newly selected candidates in an accepted improvement. Establishing the first
feasible incumbent can also earn credit. Duplicate/unchanged IDs, ties, deterioration and unrelated new bank
entries earn no credit. Lexicographic improvement uses the original phase order; objective coefficients and
normalization are never tuned. Strategy trials, credit, elapsed time and attribution size are inspectable in
result diagnostics, and attribution survives compatible checkpoints. Changing reward policy requires fresh
search state, not reuse of the old optimizer history.

This is an attribution heuristic, not proof that a generator caused an improvement. Old contributions can be
forgotten when the history cap is reached; effects through displaced candidates, bound changes or multi-round
combinations may be missed. Unit credit ignores improvement magnitude and generator CPU cost, and wall-clock
UCB allocation is not a convergence guarantee. The old novelty policy remains useful for exploration.

Run `examples/sdk/portfolio_feedback.py` for an equal-turn mechanism check. In its synthetic 30-turn case,
novelty allocation gives the useful generator 15 turns and objective 15; incumbent credit gives it 26 turns
and objective 26, with 42 retained candidates versus 75. This deliberately constructed example is neither a
wall-clock benchmark nor evidence of improvement on Hexaly/CP-SAT test instances.

## Stage 1: path generation and scoring — next experiments

- Preserve exact BL patient-week and Reuth patient-day semantics, weekly coupling and complete production
  objective terms. Client field mapping must not infer clinical or business policy.
- Mix constructive seeds, CP/MILP neighborhood solves and domain-specific heuristic operators. Use validated
  incumbents to warm-start complementary paths rather than spending every slice rebuilding a model.
- Guide destroy/repair toward scarce resources and tight time windows; retain alternatives with different
  task coverage, resources and time placement. A high local score alone cannot establish global dominance.
- Measure incremental feasibility/scoring cost and rollback correctness before accelerating more code in Rust.

Aircraft landing and the difficult packing cases remain priorities because the current scorecard shows losses.
Aircraft operators must retain landing windows, sequence-dependent separation and original early/late penalties.
Packing operators need diverse starts and deeper exchanges while checking every resource dimension exactly.

## Stage 2: conflict model and bank maintenance — next experiments

- Index task memberships and time/resource usage; use interval sweeps for overlap discovery and update only
  affected rows. Validate any incremental model against a fresh full rebuild on random bank changes.
- Keep capacity/coverage/group hyperedges and global encodings distinct from pairwise incompatibility.
- Investigate safe dominance only when replacement preserves the complete conflict/coverage/resource footprint
  and all objective terms. Never prune a complementary path on scalar local score alone.
- Track construction time, edge/membership counts, active/protected candidates, memory and eviction reasons.

The current backend rebuilds its CP-SAT model per solve; graph revisions alone do not make it incremental CP-SAT.
The invariant/evaluation DAG in local-search literature is also different from PATH's candidate conflict graph.

## Implemented: reuse completed bank solves

Checkpointed search no longer resolves an unchanged bank after a completed restricted-bank optimality or
infeasibility result. Candidate IDs are compared without copying full payloads. Any bank change triggers a
new solve, and feasible-but-unproven/unknown results are not cached as proofs. Generation continues; a bank
proof is not a claim that the original search space is exhausted. The existing asynchronous scheduler had
an analogous guard. `unchanged_bank_selection_skips` records the checkpointed reuse count.

## Stage 3: bank optimization — next experiments

- Warm-start from the validated incumbent and add bounded destroy/repair over selected candidate blocks.
- Partition selection only when all constraints and objective interactions certify component independence;
  cross-patient or weekly terms may prevent decomposition.
- Feed measured master bottlenecks into generation: missing coverage, saturated resources and incompatible
  high-value candidates. LP dual/reduced-cost pricing is an optional MILP-relaxation experiment, not information
  CP-SAT automatically supplies.
- Tune generation/master time allocation using measured marginal improvements and timeout histories, keeping
  total workers and wall-clock allowance fixed. Compare both small and large banks; alpha saturation remains
  an empirical calibration outcome rather than a global-optimum proof.

## Research provenance and benchmark gate

Adaptive selection from historical operator performance is established in
[Ropke & Pisinger (2006)](https://doi.org/10.1287/trsc.1050.0135).
[LocalSolver 1.x](https://www.fredgardi.com/downloads/LocalSolver_4OR_2010.pdf) motivates structured moves and
incremental evaluation. These public inputs do not specify current proprietary Hexaly internals. Compare
licensed API incumbent observations without attributing hidden states or algorithms from sparse callbacks.

Before enabling the new policy by default, run a predeclared paired ablation: same instances, validated starts,
objective encodings, worker ceilings, solver versions and seed set; account for construction, generation, graph
updates, selection and validation. Keep development/tuning cases separate from held-out instances. Retain misses,
errors and losing families. Report at-budget quality, time to a fixed common target, feasible-run rate and full
anytime traces, with uncertainty across seeds. Do not select only improved seeds or label an observed target
optimal without an independent proof. No all-template or universal superiority claim follows from this increment.
