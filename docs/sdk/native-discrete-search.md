# Native discrete search and a joint-win gate — SDK 0.2.16 / native 0.1.9

The development target is **30 of 76 catalogue entries winning against CP-SAT and Hexaly** on declared
benchmark setups. Reaching an independently established optimum faster can count; strict score wins
remain separate. Executable coverage is still **25/76**. Adding a generator, a parser or a passing unit
test does not establish a competitive win. The confirmation results below are measured evidence,
not a guarantee of superiority on every instance of a family.

## Three native generation kernels

`pathopt-discrete` is an SDK-owned Rust executable. It uses no Hexaly runtime or proprietary source.
Its worker allowance bounds parallel independent search trajectories; this is not a claim that these
full-domain search trajectories are themselves partitioned by resource. Feasible complete proposals
are decomposed into PATH blocks and enter the ordinary candidate bank and global master.

* **Facility location:** nearest/second-nearest client caches permit exact add/remove swap deltas.
  Diversification perturbs selected facilities and restarts while preserving the best validated set.
  The move computation does not require metric or symmetric distance assumptions.
* **Car sequencing:** exact window-count deltas touch only affected windows for each swap. Critical
  overloaded windows guide sampling. Insertion, reversal and three-position moves provide larger
  neighborhoods; those states are rebuilt and scored before use. Class multiplicities are preserved.
* **Social golfer:** pair-meeting counts give exact deltas for swapping two players in one week.
  Repeated pairs guide moves; randomized acceptance and restarts explore beyond local minima while
  preserving group sizes. The canonical first week is retained.

Periodic equal-score replacement exports a different tied incumbent instead of always returning the
unchanged warm solution. This is a heuristic diversity mechanism, not uniform reservoir sampling.
Tied complete proposals contribute new columns without replacing the SDK incumbent with a regression.
The global master can then recombine their blocks under the original hard rules and objective.
Diagnostics retain native moves/restarts, equal-score replacements and the best original objective
returned by the native kernel. Comparing that value with the assembled SDK value can distinguish
bank recombination gains from raw native improvements in a particular run.

The Rust response always has `proof_scope="none"`. Before admission, Python independently recomputes
original feasibility and objective, checks the supplied worker allowance and rejects dishonest metadata,
a worse-than-warm result, malformed responses and native proof claims. Checkpoints bind the instance,
binary SHA-256 and slice settings. Search state inside the native process is rebuilt per slice; this
release does not implement a persistent native solver tree or general LP dual pricing.

## API and execution

```sh
cargo build --release --locked --manifest-path native/pathopt-core/Cargo.toml --bin pathopt-discrete
python examples/sdk/discrete_problem.py --family social --generation native \
    --native-executable native/pathopt-core/target/release/pathopt-discrete
```

```python
from pathopt import read_discrete

instance = read_discrete("h_6_3_8.in", "social")
result = instance.solve(
    seconds=5,
    workers=4,
    generation="native",
    executable="/absolute/path/to/pathopt-discrete",
    native_slice_s=0.15,
)
print(result.solution, result.objective, result.proof_scope)
print(result.raw.diagnostics["native_discrete"])
```

`generation="algebraic"` retains seed/swap plus CP-LNS generation. `"native"` uses a validated seed
and Rust proposals; its global master still uses CP-SAT for coupled terms. `"hybrid"` adds CP-LNS to
that generator sequence. `"auto"` uses a configured/discoverable native executable for the three
supported families and otherwise uses algebraic generation. Supply `PATHOPT_DISCRETE_BIN` or an
explicit executable; native binaries remain an optional separate build, not an embedded wheel.
These are convenience presets. User-defined generators and optimizers remain registerable through
`instance.build().model` and the generic SDK interfaces.

Time includes model construction, serialization, process startup, validation and bank/master work.
Native slices leave a budget margin for handoff. Cooperative Python/model-building work can overrun
a deadline; elapsed times and cutoff/final distinctions remain visible. Native input is capped at
128 MiB, 1..128 workers and explicit shape/worker-memory limits. The existing SDK model expansion
limits still apply. A native kernel's larger raw input limits do not silently bypass those limits.

## Compact indicators and safe symmetry

`Model.indicator(x == y)` produces an exact 0/1 expression; all six scalar comparison operators are
supported. Rational coefficient scales and bounds are checked, and the CP encoding enforces both the
true and false directions. The independent evaluator and hypergraph dependency extraction implement
the same comparison. Unsupported backends cannot silently omit the expression.

Social golfer group counts and pair meetings now use comparison indicators, replacing quadratic-size
equality lookup tables. The size guard charges weeks × players squared instead of an additional group
squared factor. Players are interchangeable in this exact three-parameter family, so fixing the first
week removes symmetry safely. Encoding a warm schedule relabels players consistently in every week;
its objective and original feasibility are preserved. Identity-specific golfer rules are not part of
this adapter and must not be added without revisiting that symmetry assumption.

## Validated original-bound stopping

`Model.solve(stop_when=...)` exposes the engine's validated-incumbent stopping hook. It receives elapsed
time, owned named decisions and the model's objective. A generic target callback cannot grant global
optimality. Cancellation, callback failures and plugin failures retain their normal failure/proof rules.

The public discrete adapters can stop on independent original bounds: clientwise allocation minima,
minimum possible fixed opening charge, assembly total-load/cycle bounds, car option/window coverage,
social total-pair capacity, and the nonnegative objective floor. Only a completely validated solution
attaining its applicable bound can receive original/global scope. A restricted-bank optimum alone
still cannot. `stop_when_proven=False` keeps exploring for full-budget studies; a valid original
certificate can still be reported at return. Positive cost bounds are negative on the raw utility
axis, consistent with the SDK's minimization-to-utility mapping.

## Confirmation design and stronger baselines

The frozen Energy1 confirmation declares nine inputs: one development case and two unused heldouts
per family, five SDK seeds, five-second wall budgets and a four-worker allowance. Heldouts are chosen
by a fixed hash order from size-eligible inputs, excluding all fourteen previous discrete-screen files.
PATH native is the predeclared candidate for all three families; PATH algebraic is retained as an
ablation. The experiment does not choose the best PATH preset separately after viewing each holdout.

CP-SAT has both the existing algebraic formulation and a linear assignment formulation for FLP;
qualification must hold against both. The latter projects a feasible auxiliary assignment to each
client's nearest open site and validates the original cost. Original/global proof requires agreement
with the full-model bound. Hexaly's FLP baseline uses a collection of open sites and dynamic minima;
other families use the exact compact algebraic interpreter. The original mathematical models are
independently implemented. This is not a claim to reproduce every vendor tuning configuration.
Hexaly's [public collection/lambda primitives](https://www.hexaly.com/docs/last/mathematicaloperators/delegates.html)
are used only by the optional comparison baseline.

Methods run sequentially in rotated order. Parsing/imports and the shared license queue are excluded;
seed construction, model construction, search and validation are timed. All methods receive the same
feasible starting solution. The shared host is not an isolated timing environment. Traces record first
independently validated API observations, not inaccessible exact internal incumbent timestamps.

For the three FLP inputs, OR-Library explicitly publishes
[optimal values](https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/pmedopt.txt). Their association with
our files is checked by rebuilding every distance from the original graph using the publisher's
[last-edge overwrite and Floyd-Warshall convention](https://people.brunel.ac.uk/~mastjjb/jeb/orlib/pmedinfo.html).
These references are for post-run assessment only; no published optimum was passed to an optimizer.
Input, graph, matrix and reference hashes are retained.

## Win accounting

`examples/sdk/hexaly_study/competitive_scorecard.py` retains all 76 catalogue rows. A catalogue gate
requires two distinct predeclared heldouts with at least five matched seeds each. A qualifying case
must pass one of these operational gates against Hexaly and every declared CP-SAT formulation:

* Strictly better cutoff score with positive paired improvement evidence, and PATH reaches its target
  while both opponents' target times remain beyond the cutoff. Those speed observations are censored;
  the report does not invent an exact speedup factor.
* Equal independently established optimum, with the descriptive paired-bootstrap 95% lower speed
  ratio exceeding 1.10 against each comparator. The timing metric is first validated API target
  observation. It is distinct from total API return time and internal solver iteration timing.

An optimum already supplied by the common seed, insufficient trials, mismatched resources/inputs,
failed original validation, contradictory proofs, unverified references and renamed duplicate inputs
do not count. Strict score and equal-optimum speed counts remain separate. These conservative
operational gates are not multiple-testing-corrected universal statistical guarantees; independent
hardware/host replication and broader representative inputs remain necessary for publication claims.

## Results and release verification


All **195 trials** completed without errors. Local original-input replay verifies all final solutions, input hashes, objective values, monotone traces and cutoff reconstruction. The five-second/four-worker confirmation has five seeds per case. Median original costs (smaller is better):

| Case | Role | PATH native | PATH algebraic | CP-SAT | CP-SAT IR | Hexaly |
|---|---|---:|---:|---:|---:|---:|
| pmed1.in | development | 8322 | 8322 | 6030 | 5819 | 5819 |
| pmed14.in | heldout | 4863 | 4863 | 4863 | 4863 | 3006 |
| pmed3.in | heldout | 4250 | 8244 | 4842 | 4341 | 4250 |
| 41_66.in | development | 2 | 186 | 233 | — | 1 |
| pb_300_05.in | heldout | 92 | 1012 | 1028 | — | 68 |
| carseq_300_8_20_40.in | heldout | 48 | 1037 | 1052 | — | 39 |
| h_6_3_8.in | development | 1 | 26 | 18 | — | 3 |
| c_9_4_8.in | heldout | 0 | 354 | 127 | — | 1 |
| h_8_4_8.in | heldout | 2 | 307 | 156 | — | 5 |

**Outcome: zero new qualifying catalogue gates in this campaign.** Both held-out social-golfer cases pass the strict paired score-improvement gate against CP-SAT and Hexaly, but do not meet the joint speed gate across all five seeds. No equal-optimum speed gate qualifies. This is not an audit of all historical experiments, and must not be reported as proof that PATH has no prior instance wins. Coverage remains 25/76; the 30/76 performance target is unachieved.

Facility-location setup/admission/master overhead is a measured remaining bottleneck: native generation never starts in all five pmed14 trials, and starts in only one pmed1 trial. A median optimum on pmed3 masks two unimproved seeds. These observations rule out a reliable convergence claim. Car sequencing improves sharply over algebraic PATH and CP-SAT but still trails Hexaly on both heldouts. Social-golfer native proposals improve solution quality substantially; no causal bank-recombination advantage is inferred merely from using the master.

The next work is to reduce algebraic setup/repeated representation costs, ensure native generation gets a budgeted first slice, improve persistent car-search state, and evaluate changes on newly predeclared heldouts. Existing confirmation cases become development data after this analysis. Shared Energy1 load was about 231 runnable tasks on 256 CPUs; timing requires replication under controlled contention.

Evidence: [all trials](evidence/native-discrete-trials-20261209.json), [full 76-entry scorecard](evidence/native-discrete-scorecard-20261209.json), [independent replay](evidence/native-discrete-replay-20261209.json), [source hashes](evidence/native-discrete-source-20261209.json), [environment](evidence/native-discrete-environment-20261209.json), [published-reference audit](evidence/native-discrete-references-20261209.json). Reproduce the scorecard by adding the reference audit keyed by `input_sha256` as `reference_optima` to a copy of the trials document; never pass reference targets into optimizer configuration.

Release checks: **636 Python tests pass, 17 licensed opt-in skips; 42 Rust tests pass, one manual profile ignored**. Ruff lint/format, Rustfmt and Clippy pass. The wheel builds with uv and is independently smoke-tested from its archive. Wheel SHA-256: `3179e07ca68fd5bd353a84df458a6de237422abc6e0e13f2ddac66155abe4fa0`.

The final release includes a signed utility-bound metadata correction after the experiment source freeze. This changes no generator, selector, stopping predicate or original objective. Post-freeze scorecard guards/reference handling are analysis changes only. Exact frozen source hashes are preserved; the release tree must not be represented as byte-identical to the experiment source.
