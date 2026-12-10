# Founders' research and PATH engineering hypotheses — 2026-12-01

Sources are author manuscripts, an author-uploaded thesis and the founders' published research. The supplied
Scholar profile returned HTTP 429, so the linked original manuscripts were used. This is independent algorithm
engineering; observable convergence cannot identify proprietary current implementation details.

## Research basis

Benoist, Estellon, Gardi, Megel and Nouioua's [LocalSolver 1.x paper, §§4.1–4.2](https://www.fredgardi.com/downloads/LocalSolver_4OR_2010.pdf)
describes constrained-sum structures, coordinated alternating paths/cycles and incremental expression evaluation.
Its implication for PATH is to modify coupled decisions together and update affected quantities, rather than
expecting independent candidate edits to repair every interaction.

Gardi's [2013 habilitation, §§2.1, 3.4, 4.1–4.3](https://fredgardi.com/downloads/HDR_Gardi.pdf)
discusses changing neighborhood size, randomized exploration, restarts/reheating, incremental commit/rollback
and separate solution/bound computation. Benoist's author-uploaded [2014 habilitation](https://www.researchgate.net/publication/261027261_From_Local_Search_to_Local_Search_Programming)
examines automation of modeling, moves, incremental algorithms and search strategy. These are historical
research directions; they do not establish a current Hexaly parameter schedule.

Estellon, Gardi and Nouioua's [2009 workforce scheduling paper, §4.3](https://fredgardi.com/downloads/Estellon-Gardi-Nouioua_SLS_09_Paper.pdf)
emphasizes staged rejection, affected-node precedence updates, transactional move evaluation and independent
recomputation checks. We should measure rejected-move cost and useful evaluations per second alongside final
scores. A restart cannot compensate for an expensive evaluation kernel.

Benoist et al.'s [inventory-routing paper](https://doi.org/10.1287/trsc.1100.0360) jointly addresses routing and
inventory decisions with many randomized transformations. PATH's decomposition must permit coordinated
cross-partition alternatives and global validation. Its application-specific surrogate objective is not permission
to change a client's business weights: any search surrogate must remain separate from reported objective values.

## PATH design deductions and acceptance gates

These are our proposed engineering deductions, not claims about hidden Hexaly behavior.

| Layer | PATH change or target | Acceptance gate |
|---|---|---|
| Frequent moves | Native structured relocation, exchange and compound moves; affected loads/times/objective components only | Delta equals full evaluator, including rejected moves and rollback; measure evaluations/second |
| Stagnation | Widen repaired blocks; periodic full release; feasible restarts while preserving the validated best | Restore policy/state exactly; show recovery and retain losing performance cases |
| Coupling | Complete-solution proposals contribute coherent cross-partition paths to bank/master | All original constraints and non-additive terms independently checked |
| Selection | Reuse unchanged proven banks; exact resource reachability pruning on compatible banks | Preserve proof scope, numerical envelopes and unsupported-feature errors |
| Diversity | Retain bounded distinct alternatives and occasionally explore from them | Bound memory; test improvement on separate instances rather than novelty alone |
| Bounds | Independent analytic/exact bounds for safe early stopping | Equality with a valid original-problem bound; a bank proof or plateau is insufficient |

Current code already contains native flow insertion labels, packing ejection chains, project justification,
incumbent feedback, coherent proposals and bank pruning. It does not yet offer a generic compiled incremental
expression engine or universal automatic move synthesis. These remain substantive product work.

## Implemented experiment in 0.2.5

`ModeCPGenerator(adaptive=True, patience=2)` anchors a terminal block, enlarges random peer neighborhoods after
unchanged validated incumbents and releases all blocks periodically. It applies a strict makespan improvement
cut within each local solve. A failed restricted repair is not a global infeasibility proof. This is tree-based
repair, not the cheap incremental move kernel proposed above. The existing default is retained for comparison.

`TabuGenerator(restart_after=N)` optionally restarts a stalled partition from adapter-provided feasible
construction/repair. The best local candidate and independently validated global incumbent remain protected.
Checkpoint state records the policy and stalls; resuming with a changed policy fails explicitly. Default zero
disables restarts. This interface remains open to domain-specific operators and user optimizers.

The frozen 48-trial comparison uses the previous generic mode policy, adaptive policy, CP-SAT and licensed
Hexaly on four scheduling inputs, three seeds, twelve seconds and eight workers per solver. Two additional
inputs were selected before observing this configuration's results. They are evaluation cases, not a claim of
never having appeared in an earlier inventory. Raw observations and hashes are retained. No policy is promoted
based on a single favorable seed. Compare objective at cutoff, time to common target and normalized observed
step-gap integral; retain common-seed fallbacks, setup costs, errors and late observations explicitly.

A further optional setting, `fix_starts=False`, keeps modes fixed outside the relaxed blocks but permits joint
time repair. A regression instance improves from makespan 5 to 3 only when the frozen-mode blocks may shift.
Its benchmark run is separately labeled `PATH movable times`, after the initial policy experiment; it is not
presented as a predeclared component of that first ablation.

A separate `Hexaly structured` comparison derives machine assignment from partitioned sequence membership,
instead of retaining independent mode decisions linked to sequences. This representation hypothesis follows
the [published FJSP model](https://www.hexaly.com/templates/flexible-job-shop-problem-fjsp). It refuses non-unary
resources, zero durations, duplicate same-machine modes, nonrenewable rules and permutations rather than
omitting their semantics. Its licensed tiny optimum check passed. Original baseline rows remain preserved.
The initial launch overlapped licensed activity; the clean run is serialized after the original campaign and
all three original ft10 Hexaly seeds are replayed afterward, with original rows retained and labeled.
