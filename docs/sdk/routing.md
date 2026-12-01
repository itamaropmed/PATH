# Routing family (TSP / CVRP / CVRPTW)

Status: development release on branch `claude/path-service`. Covers three of the 20 routing templates in
the 76-entry catalogue: traveling salesman, capacitated vehicle routing and vehicle routing with time
windows. The other routing variants (pickup-and-delivery, backhauls, multi-depot, multi-trip, split
delivery, prize collecting, clustered, location-routing, inventory routing, time-dependent, arc routing,
transshipment, breaks) are not supported yet and are refused rather than approximated.

## Model and conventions

`RoutingModel` holds an integer distance matrix (node 0 is the depot), demands, vehicle capacity, a fleet
limit and optional ready/due/service times. `read_vrplib` reads VRPLIB files:

* CVRP / TSP with `EUC_2D`: TSPLIB nearest-integer Euclidean distances.
* VRPTW (any file with a `TIME_WINDOW_SECTION`): DIMACS convention, distances and times truncated to one
  decimal and stored in tenths (`scale = 10`); reported objectives divide by the scale.
* Explicit `FULL_MATRIX` weights; only node 1 as depot.

The objective is total distance with the fleet bounded by `VEHICLES` (or unbounded if absent). This is the
CVRPLIB/DIMACS convention, so results are directly comparable with published best-known solutions.
`RoutingModel.evaluate` is the single independent validator used by PATH and by every comparison method.

## Algorithm (PATH loop for routing)

1. **Native generator** `pathopt-routing` (Rust): parallel ruin-and-recreate in the style of slack
   induction by string removals: adjacent-string ruin around a random seed customer, greedy blinking
   recreate under four orderings, simulated-annealing acceptance on a global 100 -> 1 (reported units)
   temperature schedule that continues across rounds. Insertion feasibility for capacity and time windows
   is O(1) per position (forward start times, backward latest starts). An empty vehicle is opened when it is
   cheaper and the fleet allows it. On long symmetric tours (TSP), a neighbour-list 2-opt descent polishes
   each candidate; elsewhere it polishes each new best.
2. **Route bank**: every route a worker reports (best solutions and periodic accepted states) is
   revalidated in Python and stored once per customer set with its cheapest validated order.
3. **Exact master**: set covering over an LP-priced subset of the bank (incumbent routes plus the lowest
   reduced-cost columns, duals approximated from the incumbent), solved by CP-SAT with the incumbent as
   hint; duplicate visits are removed where removal saves least, and the repaired solution is accepted only
   if the full evaluator accepts it. A mid-run selection at half time and a reserved final selection over
   the whole bank are scheduled; per-round selections switch on only after a selection has improved the
   incumbent. `proof_scope="bank"` is only claimed for an exact partitioning optimum over the columns given
   to the solver, never for the instance.
4. The better of the generator and master solutions seeds the next round.

## Comparison harness

`examples/sdk/hexaly_study/routing_campaign.py` runs PATH, PATH without master (ablation), CP-SAT
(multiple-circuit model; arcs restricted to 40 nearest neighbours above 41 nodes, in which case an
`OPTIMAL` status is not a proof), OR-Tools routing (guided local search), Hexaly (list-variable model
following the published CVRP/CVRPTW templates, lateness minimized first) and PyVRP (single-threaded
reference). All methods receive the same integer instance, wall-clock budget (model construction charged)
and worker count; observations after the budget are excluded; every observation is decoded to routes and
scored by `RoutingModel.evaluate`.

## Results

See `routing-study.md` for the dated screens.
