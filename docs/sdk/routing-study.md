# Routing study (development screens)

Dated screens of the routing family against Hexaly, CP-SAT and OR-Tools routing. They are development
screens on a shared host and not the final benchmark. Every observation is decoded to routes and scored by
`RoutingModel.evaluate`. The gap is taken against the published best-known value (CVRPLIB / DIMACS VRPTW
convention).

## v1: 2026-12-01, energy1, 8 workers per method, 3 seeds, 10 s and 60 s

Setup:

- Instances: X-n110-k13, X-n228-k23, X-n303-k21, X-n513-k21 and X-n1001-k43 (CVRP); R105, RC205,
  R1_2_1, RC2_4_1 and R1_8_1 (VRPTW).
- PATH version: native 1ae16c1 with python a46659f, using the first master (an unpriced covering master).
- Host load: the 1-minute load averaged 237 on 256 logical cores during the screen, because of another
  user's jobs. Every method ran under the same load.

Median objective over 3 seeds (gap % vs best-known):

| instance | budget | PATH | PATH no-master | Hexaly | CP-SAT | OR-Tools |
|---|---|---|---|---|---|---|
| X-n110-k13 | 60 s | 14971 (0.00) | 14971 (0.00) | 14971 (0.00) | 16495 (10.18) | 15666 (4.64) |
| X-n228-k23 | 60 s | 25810 (0.26) | 25783 (0.16) | 25811 (0.27) | 31294 (21.57) | 29197 (13.42) |
| X-n303-k21 | 60 s | 21836 (0.46) | 21829 (0.43) | 21940 (0.94) | 27571 (26.84) | 24529 (12.85) |
| X-n513-k21 | 60 s | 24267 (0.27) | 24258 (0.24) | 24416 (0.89) | 34612 (43.02) | 27585 (13.98) |
| X-n1001-k43 | 60 s | 73103 (1.03) | 73023 (0.92) | 73701 (1.86) | 98342 (35.92) | 80578 (11.36) |
| R105 | 60 s | 1355.3 (0.00) | 1355.3 (0.00) | 1359.4 (0.30) | 1365.5 (0.75) | 1376.9 (1.59) |
| RC205 | 60 s | 1154.0 (0.00) | 1154.0 (0.00) | 1154.0 (0.00) | 1189.8 (3.10) | 1180.7 (2.31) |
| R1_2_1 | 60 s | 4673.6 (0.14) | 4669.6 (0.05) | 4697.3 (0.64) | 4693.5 (0.56) | 4844.0 (3.79) |
| RC2_4_1 | 60 s | 6172.7 (0.41) | 6162.5 (0.25) | 6211.2 (1.04) | 6925.8 (12.66) | 6659.3 (8.33) |
| R1_8_1 | 60 s | 37021.3 (1.86) | 36933.2 (1.62) | 37942.2 (4.39) | 41502.5 (14.19) | 39601.9 (8.96) |

Win/tie/loss on per-instance medians:

| comparison | 10 s | 60 s |
|---|---|---|
| PATH vs Hexaly | 7 / 1 / 2 | 8 / 2 / 0 |
| PATH no-master vs Hexaly | 8 / 1 / 1 | 8 / 2 / 0 |
| PATH vs CP-SAT | 10 / 0 / 0 | 10 / 0 / 0 |
| PATH vs OR-Tools routing | 10 / 0 / 0 | 10 / 0 / 0 |
| PATH vs PATH no-master | 0 / 2 / 8 | 0 / 3 / 7 |

At 10 s, Hexaly was better than PATH on X-n228-k23 (25926 vs 25981) and X-n1001-k43 (74081 vs 74560). At
60 s, PATH was better than or equal to Hexaly on all 10 instances.

Findings:

- The generator is competitive. With no master, it beats or ties Hexaly on every instance at 60 s and on
  9 of 10 at 10 s.
- The first master *costs* quality: PATH with the master is never better than without it. The master slice
  took time away from the generator and rarely improved the incumbent on large banks. This led to the
  priced covering master (commit 35e65c1), which is re-screened in v3.
- No result is below a best-known value.

## v2: TSP (dsj1000, pr1002) with 2-opt polish and the priced master

The first launch failed: dsj1000 uses `CEIL_2D`, which the reader did not support. Support was added in
commit 6e350f5, and the screen was restarted on 2026-12-01 at 18:18. Results will be added here.

## v3: PATH rerun with the priced covering master

This rerun starts automatically after v2 and uses the v1 instance set. Results will be added here.
