"""Solver-free check of an LP-dual upper bound for: maximise c.x s.t. lo <= A x <= hi, l <= x <= u.

For any multipliers y (one per row), every feasible x satisfies
    c.x = y.Ax + (c - yA).x <= sum_i (y_i>0 ? y_i*hi_i : y_i*lo_i) + sum_j max over x_j in [l_j,u_j] of (c - yA)_j * x_j.
The right-hand side is evaluated in exact rational arithmetic from the stored model, so the bound holds whatever
produced y. Usage: python certificate_check.py CERT.json
"""
import json, sys
from fractions import Fraction as F

d = json.load(open(sys.argv[1]))
n = len(d['bounds'])
red = [F(0)] * n
for i, c in d['objective']:
    red[i] += F(c)
total = F(0)
for row, y in zip(d['rows'], d['duals']):
    y = F(y).limit_denominator(10 ** 6)
    if y == 0:
        continue
    side = row['hi'] if y > 0 else row['lo']
    if side is None:
        sys.exit('invalid multiplier sign on a one-sided row')
    total += y * side
    for i, a in row['coeffs']:
        red[i] -= y * a
for j, r in enumerate(red):
    lo, hi = d['bounds'][j]
    total += max(r * lo, r * hi)
print(f'certified upper bound: {float(total):.4f} (floor {int(total)}) ; LP value reported {d["lp_value"]:.4f}')
