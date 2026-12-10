"""Additional exploratory concave log-exposure formulations for advertising."""

from __future__ import annotations

import math

from ortools.linear_solver import pywraplp
from ortools.sat.python import cp_model

EXPOSURE_SCALE = 10_000
PROFIT_SCALE = 10_000
TAIL = 12.0
BASE_STEP = 0.02


def knots():
    points = [0.0]
    while points[-1] < TAIL:
        left = points[-1]
        points.append(min(TAIL, left + min(1.0, BASE_STEP * math.exp(left / 2))))
    return points


def error_bound(data):
    # Bound for the maximized envelope at a fixed assignment, including log rounding,
    # finite tail, tangent interpolation and upward rounding of tangent coefficients.
    return (
        0.5 * data.n * max(data.values) / EXPOSURE_SCALE
        + sum(data.values) * math.exp(-TAIL)
        + sum(data.values) * BASE_STEP**2 / 8
        + data.m * (TAIL / PROFIT_SCALE + 1 / (EXPOSURE_SCALE * PROFIT_SCALE) + 1 / PROFIT_SCALE)
    )


def build(data, budget, seed, backend):
    cp = backend == "CP-SAT log-PWL"
    model = cp_model.CpModel() if cp else pywraplp.Solver.CreateSolver("SCIP")
    if not cp:
        if model is None:
            raise RuntimeError("SCIP unavailable")
        model.SetNumThreads(budget.workers)
    boolean = model.new_bool_var if cp else model.BoolVar
    integer = model.new_int_var if cp else model.IntVar
    add = model.add if cp else model.Add
    variables = [[boolean(f"x_{s}_{a}") for a in range(data.m)] for s in range(data.n)]
    for row in variables:
        add(sum(row) == 1)
    profits = []
    hint_variables = []
    hint_values = []
    for a in range(data.m):
        budget.check()
        weights = [
            round(min(TAIL, -math.log1p(-min(row[a], 1 - math.exp(-TAIL)))) * EXPOSURE_SCALE)
            for row in data.probability
        ]
        exposure = integer(0, sum(weights), f"exposure_{a}")
        add(exposure == sum(w * row[a] for w, row in zip(weights, variables)))
        value = data.values[a]
        utility = integer(0, value * PROFIT_SCALE, f"profit_{a}")
        profits.append(utility)
        for x in knots():
            slope = math.ceil(value * PROFIT_SCALE * math.exp(-x))
            intercept = math.ceil(value * PROFIT_SCALE * EXPOSURE_SCALE * (1 - math.exp(-x) * (1 + x)))
            add(EXPOSURE_SCALE * utility <= slope * exposure + intercept)
        if seed is not None:
            exp_hint = sum(weights[s] for s in range(data.n) if seed[s] == a)
            profit_hint = math.floor(value * PROFIT_SCALE * (1 - math.exp(-exp_hint / EXPOSURE_SCALE)))
            for s in range(data.n):
                if cp:
                    model.add_hint(variables[s][a], int(seed[s] == a))
                else:
                    hint_variables.append(variables[s][a])
                    hint_values.append(int(seed[s] == a))
            if cp:
                model.add_hint(exposure, exp_hint)
                model.add_hint(utility, profit_hint)
            else:
                hint_variables.extend([exposure, utility])
                hint_values.extend([exp_hint, profit_hint])
    if cp:
        model.maximize(sum(profits))
    else:
        model.Maximize(sum(profits))
        model.SetHint(hint_variables, hint_values)

    def decode(solver):
        if cp:
            return [next(a for a in range(data.m) if solver.value(row[a])) for row in variables]
        return [max(range(data.m), key=lambda a: row[a].solution_value()) for row in variables]

    return model, decode, PROFIT_SCALE
