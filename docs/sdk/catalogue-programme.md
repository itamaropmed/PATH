# The 76-template development programme

The pinned catalogue contains 76 distinct template entries. SDK 0.2.15 has **25 entries with executable comparison runners** and **51 entries needing an exact executable model/reader/validator/comparison combination**. The [seven-family expansion](discrete-coverage.md) audits 318 additional public inputs and fourteen model-construction cases. The [packing expansion](packing-variants.md) previously added BPPC/CBPP. These counters track executable support, not performance wins. Historical data-only inventories and studies retain their original dates and scope. A dataset, reference builder or plugin interface alone does not count as competitive coverage.

The objective is better quality under matched budgets, or equal quality reached sooner. Proven optima cannot be strictly improved in score. Records retain objective at cutoff and time to a common target; ties are not silently turned into wins. Individual screening outcomes do not certify a whole family.

## Execute and extend the queue

```sh
python -m examples.sdk.hexaly_study.catalogue_campaign plan /path/to/public/data plan.json --instances 2
python -m examples.sdk.hexaly_study.catalogue_campaign run plan.json results.json --ids max-cut-problem --seconds 10 --workers 8 --seeds 0 1 2
```

Data folders use the catalogue id. The planner retains all 76 rows. Unsupported requests fail before execution. Per-instance parser/solver errors are retained and remaining cases continue. Advertising currently requires its explicit one-worker comparison configuration. Rows use actual method names plus a common solver label; every comparison requires identical inputs, budgets, workers and complete seed sets.

## Current dispatch queue (sample counts from the December 1 inventory)

| Template | Data samples | Execution state |
|---|---:|---|
| advertising-campaign-problem | 2 | ready_to_attempt |
| aircraft-landing-problem-2 | 2 | ready_to_attempt |
| batch-scheduling-problem | 1 | ready_to_attempt |
| bin-packing-problem-bpp | 2 | ready_to_attempt |
| bin-packing-problem-with-conflicts-bppc | 2 | ready_to_attempt |
| branin-function | 0 | implementation_needed |
| cantilevered-beam-problem | 0 | implementation_needed |
| capacitated-arc-routing-problem-carp | 2 | implementation_needed |
| capacitated-facility-location-problem-cflp | 2 | ready_to_attempt |
| capacitated-vehicle-routing-problem-cvrp | 2 | ready_to_attempt |
| capacitated-vehicle-routing-problem-with-time-windows-and-regular-breaks | 2 | implementation_needed |
| car-sequencing | 2 | ready_to_attempt |
| car-sequencing-problem-with-colors | 2 | implementation_needed |
| clustered-vehicle-routing-cluvrp | 2 | implementation_needed |
| colored-bin-packing-problem-cbpp | 2 | ready_to_attempt |
| constrained-pit-limit-cpit | 2 | implementation_needed |
| curve-fitting-problem | 1 | implementation_needed |
| cutting-stock-problem | 2 | implementation_needed |
| dial-a-ride-problem-darp | 2 | implementation_needed |
| facility-location-problem-flp | 2 | ready_to_attempt |
| flexible-job-shop-problem-fjsp | 2 | ready_to_attempt |
| flexible-job-shop-problem-with-machine-changeover-times | 2 | implementation_needed |
| flexible-job-shop-problem-with-setup-times-fjsp-sdst | 2 | implementation_needed |
| flexible-resource-constrained-project-scheduling-problem | 2 | implementation_needed |
| flexible-resource-constrained-project-scheduling-problem-with-states-frcpsps | 2 | implementation_needed |
| flow-shop-problem | 2 | ready_to_attempt |
| group-seat-reservation-knapsack-problem-gsr-kp | 2 | implementation_needed |
| hosaki-function | 0 | implementation_needed |
| inventory-routing-problem-irp | 2 | implementation_needed |
| job-shop-scheduling-problem-jssp | 2 | ready_to_attempt |
| job-shop-scheduling-problem-with-intensity | 2 | implementation_needed |
| k-means-clustering-problem-mssc | 2 | implementation_needed |
| knapsack-problem | 2 | ready_to_attempt |
| location-routing-problem-lrp | 2 | implementation_needed |
| max-cut-problem | 2 | ready_to_attempt |
| movie-shoot-scheduling-problem-2 | 2 | implementation_needed |
| multi-depot-vehicle-routing-problem-mdvrp | 2 | implementation_needed |
| multi-mode-resource-constrained-project-scheduling-mrcpsp | 2 | ready_to_attempt |
| multi-trip-capacitated-vehicle-routing-problem-mtcvrp | 1 | implementation_needed |
| open-shop-scheduling-problem-ossp | 2 | ready_to_attempt |
| optimal-bucket-problem | 0 | implementation_needed |
| order-batching-problem | 2 | implementation_needed |
| order-picking-problem | 2 | implementation_needed |
| oven-scheduling-problem-osp | 2 | implementation_needed |
| parallel-machine-scheduling-problem-pms | 1 | ready_to_attempt |
| pickup-and-delivery-problem-with-time-windows-pdptw | 2 | implementation_needed |
| pooling | 2 | implementation_needed |
| portfolio-selection-optimization-problem | 2 | implementation_needed |
| preemptive-resource-constrained-project-scheduling-problem-prcpsp | 2 | implementation_needed |
| prize-collecting-vehicle-routing-problem-pcvrp | 2 | implementation_needed |
| project-scheduling-with-production-and-consumption-of-resources | 2 | implementation_needed |
| quadratic-assignment-problem-qap | 2 | ready_to_attempt |
| resource-availability-cost-problem-racp | 2 | implementation_needed |
| resource-constrained-parallel-machine-scheduling | 1 | implementation_needed |
| resource-constrained-project-scheduling-problem-rcpsp | 2 | ready_to_attempt |
| revenue-management-problem | 0 | implementation_needed |
| shelf-packing-problem | 2 | implementation_needed |
| simple-assembly-line-balancing-problem-salbp | 2 | ready_to_attempt |
| smallest-circle-problem | 2 | implementation_needed |
| social-golfer-problem | 2 | ready_to_attempt |
| split-delivery-vehicle-routing-sdvrp | 2 | implementation_needed |
| steel-mill-slab-design-problem | 2 | ready_to_attempt |
| stochastic-job-shop-scheduling-problem | 2 | implementation_needed |
| stochastic-packing-problem | 0 | implementation_needed |
| surgery-scheduling-problem | 1 | implementation_needed |
| time-dependent-routing-problem-with-time-windows-tdcvrptw | 2 | implementation_needed |
| toy | 0 | implementation_needed |
| traveling-salesman-problem-tsp | 2 | ready_to_attempt |
| traveling-salesman-problem-with-draft-limits-tspdl | 2 | implementation_needed |
| truck-loading-problem | 2 | implementation_needed |
| vehicle-routing-with-backhauls-vrpb | 2 | implementation_needed |
| vehicle-routing-problem-with-time-windows-cvrptw | 2 | ready_to_attempt |
| vehicle-routing-problem-with-transshipment-facilities-vrptf | 2 | implementation_needed |
| wind-farm-layout-optimization-problem-wflop | 2 | implementation_needed |
| workforce-scheduling-problem | 2 | implementation_needed |
| workforce-shift-scheduling-problem | 2 | implementation_needed |

[Machine-readable queue](evidence/catalogue-plan-20261201.json). Sample paths are relative here; regenerate the plan on the execution host. The canonical catalogue remains unchanged. Multiple earlier inventories are historical snapshots and do not override this executable queue.

## First new family in this pass: Max-Cut

`MaxCutModel` and `read_maxcut` add strict integer-weight graphs with signed and parallel edges. The optional native `pathopt-maxcut` kernel uses adjacency-local flip-gain updates, tabu exploration, warm-incumbent preservation and restarts. Native responses are independently scored before complete vertex assignments become coordinated PATH proposals. The ordinary bank selector models cross-vertex edge rewards globally. This is not an additive-only MWIS encoding or a native proof of optimality. Bank proofs retain bank scope.

Validation includes exhaustive binary-state checks of every incremental gain and repeated flip, integer envelopes, zero-budget incumbent preservation, strict reader errors, tiny oracle bounds and end-to-end SDK integration. Three public Biq Mac inputs were selected before observations for PATH/CP-SAT/licensed Hexaly, three seeds each, ten seconds and eight workers. Results remain a separate development screen.

## Work order

Complete model and validator support for additional non-scheduling families using the archived public inputs: knapsack/assignment/location, cutting/packing variants and routing. Extend scheduling variants only with their extra semantics explicitly encoded. Continuous/nonlinear and simulation templates need appropriate competitors and exactness disclosures; CP-SAT is not silently substituted for a continuous model. Each family requires boundary/infeasible tests, tiny oracles where available, independent full validation and representative held-out convergence comparisons before competitive acceptance.

The first [Max-Cut comparison](maxcut-study.md) completed all 27 trials. Input preflight exposed filename-based advertising/aircraft dispatch; explicit family selection fixes the renamed-file case and preserves legacy default detection.

Historical December 1 preflight: all 28 selected inputs for the then-15 runnable entries pass the reader/model-construction preflight after the explicit-family fix. This does not certify solver performance for all these entries. That historical 61-gap count is superseded by the current 51-gap count above.
