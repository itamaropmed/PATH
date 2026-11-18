% Multi-mode RCPSP. One fixed-size task per (activity, mode); the task of the chosen mode starts at s[i],
% the tasks of the other modes are parked in private slots beyond the horizon (never overlap anything),
% so every cumulative has fixed durations and requests (Chuffed's native propagator).
include "cumulative.mzn";
int: n;  int: M;  int: R;  int: K;
array[1..n] of int: nm;
array[1..n, 1..M] of int: dur;
array[1..n, 1..M, 1..R] of int: rr;
array[1..n, 1..M, 1..K] of int: nr;
array[1..R] of int: rcap;
array[1..K] of int: ncap;
array[1..n] of set of int: suc;
array[1..n] of int: es;
int: H;
set of int: TK = 1..n*M;
array[TK] of int: ti = [i | i in 1..n, m in 1..M];
array[TK] of int: tm = [m | i in 1..n, m in 1..M];
array[TK] of int: off = [H + 1 + sum(k in 1..t-1)(dur[ti[k], tm[k]]) | t in TK];   % private parking slots
int: BIG = H + 2 + sum(i in 1..n, m in 1..M)(dur[i, m]);
array[1..n] of var 0..H: s;
array[1..n] of var 1..M: md;
array[TK] of var 0..BIG: x;
constraint forall(i in 1..n)(md[i] <= nm[i] /\ s[i] >= es[i]);
constraint forall(t in TK)(if tm[t] > nm[ti[t]] then x[t] = off[t] else
    (md[ti[t]] = tm[t] -> x[t] = s[ti[t]]) /\ (md[ti[t]] != tm[t] -> x[t] = off[t]) endif);
constraint forall(i in 1..n, j in suc[i])(s[i] + [dur[i, m] | m in 1..M][md[i]] <= s[j]);
constraint forall(r in 1..R)(
    cumulative([x[t] | t in TK where rr[ti[t], tm[t], r] > 0 /\ dur[ti[t], tm[t]] > 0],
               [dur[ti[t], tm[t]] | t in TK where rr[ti[t], tm[t], r] > 0 /\ dur[ti[t], tm[t]] > 0],
               [rr[ti[t], tm[t], r] | t in TK where rr[ti[t], tm[t], r] > 0 /\ dur[ti[t], tm[t]] > 0],
               rcap[r]));
constraint forall(k in 1..K)(sum(i in 1..n)([nr[i, m, k] | m in 1..M][md[i]]) <= ncap[k]);
solve :: seq_search([int_search(md, input_order, indomain_min), int_search(s, smallest, indomain_min)]) minimize s[n];
output ["{\"s\": \(s), \"md\": \(md)}"];
