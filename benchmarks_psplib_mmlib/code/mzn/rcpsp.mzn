% Single-mode RCPSP (standard model, cf. Schutt, Feydy, Stuckey & Wallace 2011)
include "cumulative.mzn";
int: n;                                  % activities incl. source (1) and sink (n)
int: R;                                  % renewable resources
array[1..R] of int: cap;
array[1..n] of int: d;
array[1..n, 1..R] of int: rr;
array[1..n] of set of int: suc;
array[1..n] of int: es;                  % earliest starts (CPM)
int: H;                                  % horizon = makespan of a known feasible schedule
array[1..n] of var 0..H: s;
constraint forall(i in 1..n)(s[i] >= es[i]);
constraint forall(i in 1..n, j in suc[i])(s[i] + d[i] <= s[j]);
constraint forall(r in 1..R where sum(i in 1..n)(rr[i, r]) > 0)(
    cumulative([s[i] | i in 1..n where rr[i, r] > 0 /\ d[i] > 0],
               [d[i] | i in 1..n where rr[i, r] > 0 /\ d[i] > 0],
               [rr[i, r] | i in 1..n where rr[i, r] > 0 /\ d[i] > 0], cap[r]));
solve :: int_search(s, smallest, indomain_min) minimize s[n];
output ["{\"s\": \(s)}"];
