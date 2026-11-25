# Template coverage

Every entry below has a versioned blueprint in `templates/catalog/`. These are coverage definitions, not vendor code.

## Runnable builder ids

`assignment`, `bin_packing`, `branin`, `cvrp`, `facility_location`, `hosaki`, `job_shop`, `knapsack`, `max_cut`, `mrcpsp`, `rcpsp`, `scheduling`, `set_cover`, `tsp`, `vrptw`, `workforce`.

Finite references enforce small explicit domain limits. They are correctness examples, not scalable solvers for arbitrary sizes. `branin` and `hosaki` use the black-box adapter with GA/SA and an evaluator-based selector. Adaptation to a new data format should be a versioned loader/migration, not an edit to the search engine.

## Adding a template

Implement a ProblemAdapter and its candidate representation/operators; declare KPIs and hard/soft rules; provide any global backend encodings; register the adapter and generator; supply synthetic input and an independent checker; compare small instances with exhaustive solutions; mark the template runnable only after these checks pass.

| Template | Category | PATH status | Builder |
|---|---|---|---|
| [Advertising Campaign Problem](https://www.hexaly.com/templates/advertising-campaign-problem) | Nonlinear | planned | Not implemented |
| [Aircraft Landing Problem](https://www.hexaly.com/templates/aircraft-landing-problem-2) | Scheduling | planned | Not implemented |
| [Batch Scheduling Problem](https://www.hexaly.com/templates/batch-scheduling-problem) | Scheduling | planned | Not implemented |
| [Bin Packing Problem (BPP)](https://www.hexaly.com/templates/bin-packing-problem-bpp) | Packing | reference | bin_packing |
| [Bin Packing Problem with Conflicts (BPPC)](https://www.hexaly.com/templates/bin-packing-problem-with-conflicts-bppc) | Packing | reference | bin_packing |
| [Branin Function](https://www.hexaly.com/templates/branin-function) | Nonlinear | reference | branin |
| [Cantilevered Beam Problem](https://www.hexaly.com/templates/cantilevered-beam-problem) | Simulation | planned | Not implemented |
| [Capacitated Arc Routing Problem (CARP)](https://www.hexaly.com/templates/capacitated-arc-routing-problem-carp) | Routing | planned | Not implemented |
| [Capacitated Facility Location Problem (CFLP)](https://www.hexaly.com/templates/capacitated-facility-location-problem-cflp) | Location | reference | facility_location |
| [Capacitated Vehicle Routing Problem (CVRP)](https://www.hexaly.com/templates/capacitated-vehicle-routing-problem-cvrp) | Routing | reference | cvrp |
| [Capacitated Vehicle Routing Problem with Time Windows and Regular Breaks](https://www.hexaly.com/templates/capacitated-vehicle-routing-problem-with-time-windows-and-regular-breaks) | Routing | planned | Not implemented |
| [Car Sequencing Problem](https://www.hexaly.com/templates/car-sequencing) | Scheduling | planned | Not implemented |
| [Car Sequencing Problem with Colors](https://www.hexaly.com/templates/car-sequencing-problem-with-colors) | Scheduling | planned | Not implemented |
| [Clustered Vehicle Routing (cluVRP)](https://www.hexaly.com/templates/clustered-vehicle-routing-cluvrp) | Routing | planned | Not implemented |
| [Colored Bin Packing Problem (CBPP)](https://www.hexaly.com/templates/colored-bin-packing-problem-cbpp) | Packing | planned | Not implemented |
| [Constrained Pit Limit Problem (CPIT)](https://www.hexaly.com/templates/constrained-pit-limit-cpit) | Packing | planned | Not implemented |
| [Curve Fitting Problem](https://www.hexaly.com/templates/curve-fitting-problem) | Nonlinear | planned | Not implemented |
| [Cutting Stock Problem](https://www.hexaly.com/templates/cutting-stock-problem) | Packing | planned | Not implemented |
| [Dial-A-Ride Problem (DARP)](https://www.hexaly.com/templates/dial-a-ride-problem-darp) | Routing | planned | Not implemented |
| [Facility Location Problem (FLP)](https://www.hexaly.com/templates/facility-location-problem-flp) | Location | reference | facility_location |
| [Flexible Job Shop Problem (FJSP)](https://www.hexaly.com/templates/flexible-job-shop-problem-fjsp) | Scheduling | planned | Not implemented |
| [Flexible Job Shop Problem with Machine Changeover Times](https://www.hexaly.com/templates/flexible-job-shop-problem-with-machine-changeover-times) | Scheduling | planned | Not implemented |
| [Flexible Job Shop Problem with Setup Times (FJSP-SDST)](https://www.hexaly.com/templates/flexible-job-shop-problem-with-setup-times-fjsp-sdst) | Scheduling | planned | Not implemented |
| [Flexible Resource-Constrained Project Scheduling Problem](https://www.hexaly.com/templates/flexible-resource-constrained-project-scheduling-problem) | Scheduling | planned | Not implemented |
| [Flexible Resource-Constrained Project Scheduling Problem with States (FRCPSPS)](https://www.hexaly.com/templates/flexible-resource-constrained-project-scheduling-problem-with-states-frcpsps) | Scheduling | planned | Not implemented |
| [Flow Shop Problem](https://www.hexaly.com/templates/flow-shop-problem) | Scheduling | planned | Not implemented |
| [Group Seat Reservation Knapsack Problem (GSR-KP)](https://www.hexaly.com/templates/group-seat-reservation-knapsack-problem-gsr-kp) | Packing | planned | Not implemented |
| [Hosaki Function](https://www.hexaly.com/templates/hosaki-function) | Simulation | reference | hosaki |
| [Inventory Routing Problem (IRP)](https://www.hexaly.com/templates/inventory-routing-problem-irp) | Routing | planned | Not implemented |
| [Job Shop Scheduling Problem (JSSP)](https://www.hexaly.com/templates/job-shop-scheduling-problem-jssp) | Scheduling | reference | job_shop |
| [Job Shop Scheduling Problem with Intensity](https://www.hexaly.com/templates/job-shop-scheduling-problem-with-intensity) | Scheduling | planned | Not implemented |
| [K-Means Clustering Problem (MSSC)](https://www.hexaly.com/templates/k-means-clustering-problem-mssc) | Location | planned | Not implemented |
| [Knapsack Problem](https://www.hexaly.com/templates/knapsack-problem) | Packing | reference | knapsack |
| [Location Routing Problem (LRP)](https://www.hexaly.com/templates/location-routing-problem-lrp) | Routing | planned | Not implemented |
| [Max-Cut Problem](https://www.hexaly.com/templates/max-cut-problem) | Location | reference | max_cut |
| [Movie Shoot Scheduling Problem](https://www.hexaly.com/templates/movie-shoot-scheduling-problem-2) | Scheduling | planned | Not implemented |
| [Multi Depot Vehicle Routing Problem (MDVRP)](https://www.hexaly.com/templates/multi-depot-vehicle-routing-problem-mdvrp) | Routing | planned | Not implemented |
| [Multi-Mode Resource-Constrained Project Scheduling (MRCPSP)](https://www.hexaly.com/templates/multi-mode-resource-constrained-project-scheduling-mrcpsp) | Scheduling | reference | mrcpsp |
| [Multi-Trip Capacitated Vehicle Routing Problem (MTCVRP)](https://www.hexaly.com/templates/multi-trip-capacitated-vehicle-routing-problem-mtcvrp) | Routing | planned | Not implemented |
| [Open Shop Scheduling Problem (OSSP)](https://www.hexaly.com/templates/open-shop-scheduling-problem-ossp) | Scheduling | planned | Not implemented |
| [Optimal Bucket Problem](https://www.hexaly.com/templates/optimal-bucket-problem) | Nonlinear | planned | Not implemented |
| [Order Batching Problem](https://www.hexaly.com/templates/order-batching-problem) | Routing | planned | Not implemented |
| [Order Picking Problem](https://www.hexaly.com/templates/order-picking-problem) | Routing | planned | Not implemented |
| [Oven Scheduling Problem (OSP)](https://www.hexaly.com/templates/oven-scheduling-problem-osp) | Scheduling | planned | Not implemented |
| [Parallel Machine Scheduling Problem (PMS)](https://www.hexaly.com/templates/parallel-machine-scheduling-problem-pms) | Scheduling | planned | Not implemented |
| [Pickup and Delivery Problem with Time Windows (PDPTW)](https://www.hexaly.com/templates/pickup-and-delivery-problem-with-time-windows-pdptw) | Routing | planned | Not implemented |
| [Pooling Problem](https://www.hexaly.com/templates/pooling) | Nonlinear | planned | Not implemented |
| [Portfolio Selection Optimization Problem](https://www.hexaly.com/templates/portfolio-selection-optimization-problem) | Nonlinear | planned | Not implemented |
| [Preemptive Resource-Constrained Project Scheduling Problem (PRCPSP)](https://www.hexaly.com/templates/preemptive-resource-constrained-project-scheduling-problem-prcpsp) | Scheduling | planned | Not implemented |
| [Prize-Collecting Vehicle Routing Problem (PCVRP)](https://www.hexaly.com/templates/prize-collecting-vehicle-routing-problem-pcvrp) | Routing | planned | Not implemented |
| [Project Scheduling with Production and Consumption of Resources](https://www.hexaly.com/templates/project-scheduling-with-production-and-consumption-of-resources) | Scheduling | planned | Not implemented |
| [Quadratic Assignment Problem (QAP)](https://www.hexaly.com/templates/quadratic-assignment-problem-qap) | Location | planned | Not implemented |
| [Resource Availability Cost Problem (RACP)](https://www.hexaly.com/templates/resource-availability-cost-problem-racp) | Scheduling | planned | Not implemented |
| [Resource-Constrained Parallel Machine Scheduling Problem](https://www.hexaly.com/templates/resource-constrained-parallel-machine-scheduling) | Scheduling | planned | Not implemented |
| [Resource-Constrained Project Scheduling Problem (RCPSP)](https://www.hexaly.com/templates/resource-constrained-project-scheduling-problem-rcpsp) | Scheduling | reference | rcpsp |
| [Revenue Management Problem](https://www.hexaly.com/templates/revenue-management-problem) | Simulation | planned | Not implemented |
| [Shelf Packing Problem](https://www.hexaly.com/templates/shelf-packing-problem) | Packing | planned | Not implemented |
| [Simple Assembly Line Balancing Problem (SALBP)](https://www.hexaly.com/templates/simple-assembly-line-balancing-problem-salbp) | Scheduling | planned | Not implemented |
| [Smallest Circle Problem](https://www.hexaly.com/templates/smallest-circle-problem) | Location | planned | Not implemented |
| [Social Golfer Problem](https://www.hexaly.com/templates/social-golfer-problem) | Scheduling | planned | Not implemented |
| [Split Delivery Vehicle Routing Problem (SDVRP)](https://www.hexaly.com/templates/split-delivery-vehicle-routing-sdvrp) | Routing | planned | Not implemented |
| [Steel Mill Slab Design Problem](https://www.hexaly.com/templates/steel-mill-slab-design-problem) | Packing | planned | Not implemented |
| [Stochastic Job Shop Scheduling Problem](https://www.hexaly.com/templates/stochastic-job-shop-scheduling-problem) | Scheduling | planned | Not implemented |
| [Stochastic Packing Problem](https://www.hexaly.com/templates/stochastic-packing-problem) | Packing | planned | Not implemented |
| [Surgery Scheduling Problem](https://www.hexaly.com/templates/surgery-scheduling-problem) | Scheduling | planned | Not implemented |
| [Time-Dependent Routing Problem with Time Windows (TDCVRPTW)](https://www.hexaly.com/templates/time-dependent-routing-problem-with-time-windows-tdcvrptw) | Routing | planned | Not implemented |
| [Toy](https://www.hexaly.com/templates/toy) | Packing | planned | Not implemented |
| [Traveling Salesman Problem (TSP)](https://www.hexaly.com/templates/traveling-salesman-problem-tsp) | Routing | reference | tsp |
| [Traveling Salesman Problem with Draft Limits (TSPDL)](https://www.hexaly.com/templates/traveling-salesman-problem-with-draft-limits-tspdl) | Routing | planned | Not implemented |
| [Truck Loading Problem](https://www.hexaly.com/templates/truck-loading-problem) | Packing | planned | Not implemented |
| [Vehicle Routing Problem with Backhauls (VRPB)](https://www.hexaly.com/templates/vehicle-routing-with-backhauls-vrpb) | Routing | planned | Not implemented |
| [Vehicle Routing Problem with Time Windows (CVRPTW)](https://www.hexaly.com/templates/vehicle-routing-problem-with-time-windows-cvrptw) | Routing | reference | vrptw |
| [Vehicle Routing Problem with Transshipment Facilities (VRPTF)](https://www.hexaly.com/templates/vehicle-routing-problem-with-transshipment-facilities-vrptf) | Routing | planned | Not implemented |
| [Wind Farm Layout Optimization Problem (WFLOP)](https://www.hexaly.com/templates/wind-farm-layout-optimization-problem-wflop) | Location | planned | Not implemented |
| [Workforce Scheduling Problem](https://www.hexaly.com/templates/workforce-scheduling-problem) | Scheduling | planned | Not implemented |
| [Workforce Shift Scheduling Problem](https://www.hexaly.com/templates/workforce-shift-scheduling-problem) | Scheduling | planned | Not implemented |

Every runnable builder has a synthetic input in `examples/sdk/templates/`. Applications can instantiate `TemplateRegistry`, register a new versioned builder, and use it without changing this package.
