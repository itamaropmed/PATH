# Search mechanisms, black-box evidence and independent PATH generation — 0.2.19

PATH's runtime does not call, link or depend on Hexaly. The user authorized isolated licensed
black-box experiments; those live under `examples/sdk/hexaly_study` and are not part of generation,
bank selection or the core wheel. Import-blocking tests exercise native continuation with every
`hexaly` import forbidden. The optional comparison extra remains separate from core installation.

## Published mechanisms versus inferred behavior

The [2011 LocalSolver paper](https://www.fredgardi.com/downloads/LocalSolver_4OR_2010.pdf) describes
structure-preserving variable-size moves, incremental evaluation and dynamic move selection using
acceptance/improvement rates. Its examples include cycles preserving assignment/count constraints.
The [assembly-line paper](https://www.hexaly.com/wp-content/uploads/2022/04/solving-the-assembly-line-balancing-problem-with-localSolver.pdf)
describes partial destroy/repair and packing ejection chains. These are documented historical
mechanisms, not a disclosure of Hexaly 15's exact current implementation. The authors' emphasis on
move diversity and efficient evaluation is also explicit in [Gardi's research account](https://www.fredgardi.com/).
PATH implements its own code and validation; no vendor source is copied.

Beyond reading papers, the isolated experiment tests uninterrupted execution versus rebuilding a
new optimizer from its best incumbent, changing the seed, and applying three multiplicity-preserving
swaps before restart. There are two exposed development inputs, four seeds, four arms, eight seconds
and four workers per trial. A fixed split occurs at four seconds. Order rotates across seeds.
All model construction, restart and validation work is charged; license queue time is separate.

| Development input | Continuous | Warm/same seed | Warm/new seed | Perturb/new seed |
|---|---:|---:|---:|---:|
| pb_300_09.in | 28.5 | 29 | 29 | 29 |
| carseq_300_8_20_78.in | 31.5 | 30.5 | 33 | 33 |

These four-seed medians do not establish a reliable restart/kick advantage. Rebuilding costs and
nondeterministic prefix quality confound a pure memory interpretation. The observations do not identify
an internal temperature, acceptance rule or private solver state. All 32 final solutions and retained
best-incumbent snapshots pass independent original-input replay. Median normalized Hamming changes
between recorded improving snapshots are about 0.06 and 0.083; several unobserved moves may occur
between callbacks, so these are **not** measurements of individual move sizes or rejected states.
Modern [statistics documentation](https://www.hexaly.com/docs/last/pythonapi/optimizer/hxstatistics.html)
exposes runtime/iterations, not a complete search trajectory. No deprecated accepted-move counter is
used to infer an internal mechanism. This is behavioral hypothesis testing, not a claim to have
recovered proprietary internals.

## Built-in structured cycles for client models

`Model` now registers `structured_cycles` (alias `structured`). It recognizes direct-variable
`global_cardinality` and `all_different` rules, chooses a component and rotates 2..k assignments.
The recognized count/permutation structure is preserved by construction. Every other hard rule,
variable bound and the complete original objective is still checked before a proposal is emitted.
Overlapping or additional rules can reject a trial; they are never relaxed implicitly.

Cycle lengths receive positive exploration weight and feedback from their own accepted/improving
rates. These are search-policy counters, not altered business weights. The default is descent with
tie exploration; an explicit nonnegative `temperature` enables worse-current-state acceptance in
objective units. The validated global incumbent remains protected independently of that current state.
This generic implementation uses full model evaluation, not a general incremental-expression DAG.
It does not implement the paper's full cross-constraint ejection-chain machinery.

```python
from pathopt import Model, PluginSpec

m = Model("assignment", cp_presolve=False)
x = [m.int_var(0, 2, name=f"slot_{i}") for i in range(4)]
m.global_cardinality(x, [1, 1, 2])
m.constraint(x[0] != x[1])
m.minimize(m.window_excess(x, window=2, capacity=2) + 2*x[0])
result = m.solve(
    seconds=5, workers=4,
    generators=["cpsat_lns", PluginSpec(name="structured_cycles", parameters={"max_cycle": 4})],
    checkpoint_path="assignment.json",
)
```

A feasible seed is needed: include a construction/CP generator or supply one through the existing
custom proposal interface. An explicitly selected cycle generator with no recognized structure
raises a configuration error. Maximum cycle length is bounded to 2..16. Checkpoints retain the
current point, problem fingerprint and adaptive counters with owned copies and configuration checks.
The non-native/hybrid discrete paths use this helper for car sequencing, social golfer and QAP;
custom generators and the existing GA/SA/tabu interfaces remain available.

## Opt-in native continuation

The native car and social kernels can export validated worker trajectories, RNG state, plateau
counters and local-history values. `native_continuation=True` restores these across subprocess slices;
a better bank/master incumbent can replace one worker's current trajectory while other workers keep
exploring. The processes and derived caches are rebuilt: this is neither a persistent native process
nor bit-for-bit equivalence to uninterrupted execution. Native optimality scope remains `none`.

The continuation object is bound to the complete original instance. Rust and Python independently
validate every retained assignment, multiplicity/group size, counter range and worker allowance.
Checkpoint snapshots own their data; incompatible/corrupt states fail transactionally. A changed
runtime worker allowance resets trajectory memory and records that reset. Request protocol 2 is used
only for continuation; legacy protocol 1 stays supported. Opt-in requires native core 0.1.11; existing
legacy executables can still run reset-mode generation.

```python
result = instance.solve(
    seconds=30, workers=4, generation="native",
    native_continuation=True,
    checkpoint_path="search.json",
)
resumed = instance.solve(
    seconds=30, workers=4, generation="native",
    native_continuation=True,
    resume_from="search.json",
)
```

The high-level discrete API also passes explicit replan/cancellation through to the engine and
returns a safe no-solution/cancelled status when construction exhausts its budget. Resume requires
compatible data/configuration; changed data needs explicit replanning. Checkpoint compatibility for
this native generator advances to version 2. Old profiles/checkpoints are not silently migrated.
Diagnostics now distinguish native requested and elapsed wall milliseconds and retained/resumed
workers. Those milliseconds are not multiplied core-seconds or opaque Hexaly iteration counts.

Continuation is **opt-in**, not the default: on the two exposed development inputs, a three-seed,
three-second ablation did not show a consistent gain over reset mode. The default was kept unchanged
before any new heldout outcome was viewed. Retaining an experimental mechanism does not establish
its superiority. A separate improvement computes original car-validator loads with prefix sums;
its results are tested against literal window-slice oracles independently of the Rust evaluator.

## Prospective comparison and release gates

The frozen study selects `pb_300_08.in` and `pb_200_06.in` by input hash, excluding all inputs from the
previous discrete/car studies. It has five seeds, five seconds, four workers and six separately reported
methods: default native PATH, explicit continuation, structured algebraic PATH, direct one-hot CP-SAT,
algebraic CP-SAT IR and isolated Hexaly. No per-input best-of-mode selection is used for the catalogue
scorecard. Coverage remains 25/76; the 30/76 target is separate from adding these mechanisms.

All **60 prospective trials** finish without errors and pass local independent original-input replay,
input SHA, final objective, monotone trace and budget-cutoff checks. All 109 frozen source/package
file hashes match the release implementation. Five-seed median original costs (smaller is better):

| Fresh heldout | Default native PATH | Opt-in continuation | Structured algebraic PATH | CP-SAT one-hot | CP-SAT IR | Hexaly |
|---|---:|---:|---:|---:|---:|---:|
| pb_300_08.in | 28 | 28 | 729 | 118 | 948 | **16** |
| pb_200_06.in | 15 | 16 | 345 | 56 | 603 | **9** |

Continuation ties one median and worsens the other; these results support retaining it as opt-in,
not promoting it as a universal improvement. Default PATH beats both CP-SAT formulations here but
still trails Hexaly. Generic cycle search remains far behind the specialized native kernel and the
stronger CP-SAT comparator on these inputs. **No new joint catalogue gate qualifies.** Coverage stays
25/76 and the 30/76 target remains open. No per-case best-of-mode result is substituted for the
predeclared default candidate. These observations also do not establish general family superiority.

[All confirmation trials](evidence/search-confirmation-trials-20261210.json),
[76-entry scorecard](evidence/search-confirmation-scorecard-20261210.json),
[independent replay](evidence/search-confirmation-replay-20261210.json),
[frozen source](evidence/search-confirmation-source-20261210.json),
[environment](evidence/search-confirmation-environment-20261210.json).

The isolated probe's full snapshots are retained in a deterministic
[gzip archive](evidence/search-blackbox-trials-20261210.json.gz), with decompressed-content SHA and
all per-arm scores in the [readable summary](evidence/search-blackbox-summary-20261210.json).
Compression removes pretty-printed checkout bulk, not observations; decompression reproduces the
exact original bytes. [Snapshot replay](evidence/search-blackbox-replay-20261210.json) and
[probe source hashes](evidence/search-blackbox-source-20261210.json) preserve the separate older
probe implementation. No private client records, license contents or proprietary source are included.

## Release verification and practical next steps

The local final full suite passes 683 tests (17 licensed skips), followed by 11 passing continuation
checks including one additional worker-allowance test. Native Rust passes 48 tests (one manual
profile ignored), with Rustfmt/Clippy and Ruff checks passing. The wheel imports independently of the
editable checkout and passes generic-cycle and native-continuation solves. Wheel SHA-256: `b9852a3d77f26e9737bf42d002274cf3dce2a562e82fba224885c045a19c58ac`.
Code commit `3dc9fda` passes both GitHub workflows: **684 Python tests (17 licensed opt-in skips),
48 Rust tests (one manual profile ignored)**, lint, formatting, Clippy, runnable examples and wheel
installation. [Push CI](https://github.com/itamaropmed/PATH/actions/runs/48546202061),
[PR CI](https://github.com/itamaropmed/PATH/actions/runs/48546214373). The final follow-up changes only
documentation/evidence; frozen confirmation source hashes still match the tested implementation.

The evidence favors investing in richer objective-directed moves and faster generic incremental
evaluation rather than simply adding restarts or changing business weights. Neither the small
black-box experiment nor the new generators disclose Hexaly's private algorithm. Further work needs
new development hypotheses followed by new holdouts, keeping independent implementation and
original-rule validation throughout.
