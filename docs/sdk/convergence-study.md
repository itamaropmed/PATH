# Convergence experiments — 2026-12-01

Four public scheduling cases, three seeds, twelve-second scoring cutoff and eight workers per solver. The initial paired study compares previous generic PATH, adaptive repair, CP-SAT and the original Hexaly encoding. Joint-time repair and a collection-derived Hexaly encoding are subsequent separately executed experiments. All losses remain visible. This is shared-host development evidence, not universal superiority or a vendor benchmark reproduction.

![Observed convergence](evidence/convergence-20261201.png)

Lines are median recorded best-so-far makespans; bands span three seeds. Missing feasible incumbents count as infinity for the median, so curves cannot improve merely by dropping missing trials. Bands are shown only when all three observations exist. Curves are step functions without smoothing. Callback cadence differs across backends.

| Instance | Previous PATH | Adaptive | Joint-time | CP-SAT | Hexaly original | Hexaly structured |
|---|---:|---:|---:|---:|---:|---:|
| Mk02.fjs | 27 | 28 | 28 | 26 | 29 | 29 |
| Mk03.fjs | 204 | 204 | 204 | 204 | 222 | 213 |
| ft10.txt | 930 | 939 | 942 | 930 | 940 | 940 |
| la02.txt | 655 | 655 | 655 | 655 | 655 | 655 |

The first adaptive policy ties the previous policy on two median scores and loses on two. Joint-time repair addresses a genuine tiny-model barrier but is also weaker on two medians in this screen. Neither is promoted to default. Previous PATH ties CP-SAT on three median final objectives and loses on Mk02; CP-SAT generally has the stronger early curve. Previous PATH beats both Hexaly encodings on three medians and ties on la02. These statements apply to these comparison models and inputs only.

The structured Hexaly encoding improves Mk03 from median 222 to 213, but remains above 204. On ft10 its final median remains 940 while median normalized observed gap integral improves from 0.375 to 0.081. This supports the representation hypothesis, not an inference of proprietary move internals. PATH joint-time repair reduces its ft10 median integral from 0.250 to 0.108, while worsening final median score from 930 to 942. Fast initial progress and sustained improvement must be evaluated separately.

The integral is the time average of recorded best-so-far distance to the common reference, normalized by the initial seed distance. Before a validated incumbent is observed the normalized gap is one. Smaller is better; the measure is not an optimality proof. The reference is common across methods on each case and identified in the evidence as best observed or backed by a recorded comparator global proof.

The initial structured-baseline launch overlapped licensed activity. Its partial rows are excluded but preserved. The clean structured campaign runs after the initial study. All three original ft10 Hexaly seeds are then replayed serially because seeds 1 and 2 may contain license-wait overhead; only replay rows supply the original Hexaly ft10 summary. All original records remain in the dated workspace bundle. There are 72 analyzed rows, plus preserved originals/replays/excluded attempts. The subsequent joint-time campaign is unlicensed and independent of the license queue. Host contention still limits timing conclusions.

[Per-seed evidence and metrics](evidence/convergence-20261201.json) contains statuses, proof scopes, target hits, integrals, seed outcomes and a full-record hash. Full traces, source hashes and excluded attempts remain in the local `path_convergence_20261201` artifact folder and dated Energy1 study folders. License data and private patient data are excluded.

See [founders’ research deductions and remaining architecture work](founders-research.md). The next algorithmic target is cheap affected-state structured moves with independent delta/rollback checks, coupled with coordinated repair and the existing bank/hypergraph master. A generic compiled incremental expression engine remains unimplemented.
