"""The production Hexaly model as CP-SAT sub-problems: free some assignment decisions, fix the rest to an incumbent.

Reads the flat expression graph written by tools/hx_export.py. Every expression whose value does not depend on a
free decision is folded to its value under the incumbent (in floating point, as Hexaly evaluates it); the rest is
translated exactly: linear arithmetic with integer coefficients (each expression carries its own integer scale, so
fractional constants such as 8.5 paid hours stay exact), reified comparisons and boolean logic. Hard constraints are
posted directly. Objectives are solved in their priority order.
"""

import json
import time
from fractions import Fraction
from math import lcm
from pathlib import Path

import numpy as np
from ortools.sat.python import cp_model

BIG = 10**12


class Graph:
    def __init__(self, folder: Path):
        data = np.load(folder / 'model.npz')
        meta = json.loads((folder / 'meta.json').read_text())
        self.ops = meta['ops']
        self.op = data['op'].tolist()
        self.start = data['start'].tolist()
        self.operands = data['operands'].tolist()
        self.const = data['const'].tolist()
        self.constraints = data['constraints'].tolist()
        self.constraint_set = set(self.constraints)
        self.objectives = data['objectives'].tolist()
        self.objective_names = meta['objective_names']
        self.decision_of = {int(k): tuple(v) for k, v in meta['decisions'].items()}
        self.index_of = {v: k for k, v in self.decision_of.items()}
        self.constraint_names = {int(k): v for k, v in meta.get('constraint_names', {}).items()}
        self.n = len(self.op)
        code = {name: i for i, name in enumerate(self.ops)}
        self.code = code
        operands = data['operands']
        starts = data['start']
        counts = np.diff(starts)
        owners = np.repeat(np.arange(self.n), counts)
        order = np.argsort(operands, kind='stable')
        self.parent_list = owners[order]
        self.parent_start = np.searchsorted(operands[order], np.arange(self.n + 1))

    def kids(self, i: int) -> list[int]:
        return self.operands[self.start[i]:self.start[i + 1]]

    def evaluate(self, assignment: set[int]) -> list[float]:
        """Value of every expression when exactly the decisions in `assignment` are 1."""
        c = self.code
        vals = [0.0] * self.n
        for i in range(self.n):
            vals[i] = self._value(i, vals, assignment, c)
        return vals

    def reevaluate(self, vals: list[float], nodes: list[int], assignment: set[int]) -> None:
        for i in nodes:
            vals[i] = self._value(i, vals, assignment, self.code)

    def _value(self, i: int, vals: list[float], assignment: set[int], c: dict) -> float:
        o = self.op[i]
        k = self.operands[self.start[i]:self.start[i + 1]]
        if o == c['CONST']:
            return self.const[i]
        if o == c['BOOL']:
            return 1.0 if i in assignment else 0.0
        if o == c['SUM']:
            return sum(vals[j] for j in k)
        if o == c['SUB']:
            return vals[k[0]] - vals[k[1]]
        if o == c['PROD']:
            p = 1.0
            for j in k:
                p *= vals[j]
            return p
        if o == c['MAX']:
            return max(vals[j] for j in k)
        if o == c.get('MIN', -1):
            return min(vals[j] for j in k)
        if o == c['NOT']:
            return 0.0 if vals[k[0]] else 1.0
        if o == c['AND']:
            return 1.0 if all(vals[j] for j in k) else 0.0
        if o == c['OR']:
            return 1.0 if any(vals[j] for j in k) else 0.0
        a, b = vals[k[0]], vals[k[1]]
        if o == c['LT']:
            return float(a < b)
        if o == c['LEQ']:
            return float(a <= b)
        if o == c['GEQ']:
            return float(a >= b)
        if o == c.get('GT', -1):
            return float(a > b)
        if o == c['EQ']:
            return float(a == b)
        if o == c.get('NEQ', -1):
            return float(a != b)
        raise ValueError(f'operator {self.ops[o]} not supported')

    def dirty(self, free: set[int]) -> list[int]:
        """Expressions that depend on a free decision, in creation (topological) order."""
        seen = np.zeros(self.n, dtype=bool)
        frontier = np.fromiter(free, dtype=np.int64)
        seen[frontier] = True
        while frontier.size:
            lo, hi = self.parent_start[frontier], self.parent_start[frontier + 1]
            sizes = hi - lo
            if not sizes.sum():
                break
            idx = np.repeat(lo - np.cumsum(np.r_[0, sizes[:-1]]), sizes) + np.arange(sizes.sum())
            parents = np.unique(self.parent_list[idx])
            parents = parents[~seen[parents]]
            seen[parents] = True
            frontier = parents
        return np.flatnonzero(seen).tolist()


def frac(x: float) -> Fraction:
    return Fraction(x).limit_denominator(10**6)


class Lin:
    """sum(coef * var) + const, all divided by scale."""
    __slots__ = ('terms', 'const', 'scale')

    def __init__(self, terms: dict, const: int, scale: int):
        self.terms, self.const, self.scale = terms, const, scale

    def rescaled(self, scale: int) -> 'Lin':
        f = scale // self.scale
        return Lin({v: c * f for v, c in self.terms.items()}, self.const * f, scale)


class Translator:
    def __init__(self, graph: Graph, vals: list[float], free: set[int], hint: set[int]):
        self.g, self.base, self.free = graph, vals, free
        self.folded: dict[int, float] = {}
        self.m = cp_model.CpModel()
        self.sym: dict[int, object] = {}
        self.bounds: dict = {}
        self.decision_var: dict[int, cp_model.IntVar] = {}
        for d in free:
            v = self.m.NewBoolVar(f'x{d}')
            self.decision_var[d] = v
            self.bounds[v] = (0, 1)
            self.sym[d] = Lin({v: 1}, 0, 1)
            self.m.AddHint(v, 1 if d in hint else 0)

    def value(self, j: int) -> float:
        return self.folded.get(j, self.base[j])

    def fold(self, i: int, value: float) -> None:
        self.folded[i] = value
        self.sym.pop(i, None)

    def put(self, i: int, s) -> None:
        if isinstance(s, Lin) and not s.terms:
            self.fold(i, s.const / s.scale)
        elif isinstance(s, bool):
            self.fold(i, float(s))
        else:
            self.sym[i] = s

    def lin_of(self, j: int) -> Lin:
        s = self.sym.get(j)
        if s is None:
            q = frac(self.value(j))
            return Lin({}, q.numerator, q.denominator)
        if isinstance(s, Lin):
            return s
        if s not in self.bounds:
            return Lin({s.Not(): -1}, 1, 1)
        return Lin({s: 1}, 0, 1)

    def lit_of(self, j: int):
        s = self.sym.get(j)
        if s is None:
            return bool(self.value(j))
        if isinstance(s, Lin):
            if s.scale == 1 and s.const == 0 and len(s.terms) == 1:
                (v, c), = s.terms.items()
                if c == 1 and self.bounds.get(v) == (0, 1):
                    return v
            b = self.m.NewBoolVar('')
            self.m.Add(self.expr(s) != 0).OnlyEnforceIf(b)
            self.m.Add(self.expr(s) == 0).OnlyEnforceIf(b.Not())
            self.bounds[b] = (0, 1)
            return b
        return s

    @staticmethod
    def expr(lin: Lin):
        return sum(c * v for v, c in lin.terms.items()) + lin.const

    def range_of(self, lin: Lin) -> tuple[int, int]:
        lo = hi = lin.const
        for v, c in lin.terms.items():
            a, b = self.bounds[v]
            lo += min(c * a, c * b)
            hi += max(c * a, c * b)
        return lo, hi

    def materialize(self, lin: Lin) -> Lin:
        lo, hi = self.range_of(lin)
        v = self.m.NewIntVar(lo, hi, '')
        self.m.Add(v == self.expr(lin))
        self.bounds[v] = (lo, hi)
        return Lin({v: 1}, 0, lin.scale)

    def add_lins(self, lins: list[Lin], signs: list[int]) -> Lin:
        scale = 1
        for x in lins:
            scale = lcm(scale, x.scale)
        terms: dict = {}
        const = 0
        for x, s in zip(lins, signs):
            x = x.rescaled(scale)
            const += s * x.const
            for v, c in x.terms.items():
                terms[v] = terms.get(v, 0) + s * c
        return Lin({v: c for v, c in terms.items() if c}, const, scale)

    def compare(self, a: Lin, b: Lin, kind: str, enforce: bool):
        d = self.add_lins([a, b], [1, -1])
        e = self.expr(d)
        pos = {'LT': e < 0, 'LEQ': e <= 0, 'GEQ': e >= 0, 'GT': e > 0, 'EQ': e == 0, 'NEQ': e != 0}[kind]
        if enforce:
            self.m.Add(pos)
            return True
        neg = {'LT': e >= 0, 'LEQ': e > 0, 'GEQ': e < 0, 'GT': e <= 0, 'EQ': e != 0, 'NEQ': e == 0}[kind]
        lo, hi = self.range_of(d)
        always = {'LT': hi < 0, 'LEQ': hi <= 0, 'GEQ': lo >= 0, 'GT': lo > 0}.get(kind)
        never = {'LT': lo >= 0, 'LEQ': lo > 0, 'GEQ': hi < 0, 'GT': hi <= 0}.get(kind)
        if always:
            return True
        if never:
            return False
        b = self.m.NewBoolVar('')
        self.bounds[b] = (0, 1)
        self.m.Add(pos).OnlyEnforceIf(b)
        self.m.Add(neg).OnlyEnforceIf(b.Not())
        return b

    def translate(self, nodes: list[int]) -> None:
        g, c = self.g, self.g.code
        name = {v: k for k, v in c.items()}
        for i in nodes:
            if i in self.free:
                continue
            o = name[g.op[i]]
            k = g.kids(i)
            enforce = i in g.constraint_set
            if o in ('SUM', 'SUB'):
                lin = self.add_lins([self.lin_of(j) for j in k], [1] + [1 if o == 'SUM' else -1] * (len(k) - 1))
                self.put(i, self.materialize(lin) if len(lin.terms) > 64 else lin)
            elif o == 'PROD':
                lin_parts = [j for j in k if j in self.sym]
                factor = Fraction(1)
                for j in k:
                    if j not in self.sym:
                        factor *= frac(self.value(j))
                if not lin_parts or factor == 0:
                    self.fold(i, float(factor) if not lin_parts else 0.0)
                    continue
                if len(lin_parts) == 1:
                    x = self.lin_of(lin_parts[0])
                    self.put(i, Lin({v: cc * factor.numerator for v, cc in x.terms.items()},
                                    x.const * factor.numerator, x.scale * factor.denominator))
                else:
                    self.put(i, self.product(lin_parts, factor))
            elif o in ('MAX', 'MIN'):
                parts = [self.lin_of(j) for j in k]
                scale = 1
                for x in parts:
                    scale = lcm(scale, x.scale)
                parts = [x.rescaled(scale) for x in parts]
                lo = min(self.range_of(x)[0] for x in parts)
                hi = max(self.range_of(x)[1] for x in parts)
                v = self.m.NewIntVar(lo, hi, '')
                self.bounds[v] = (lo, hi)
                if o == 'MAX':
                    self.m.AddMaxEquality(v, [self.expr(x) for x in parts])
                else:
                    self.m.AddMinEquality(v, [self.expr(x) for x in parts])
                self.put(i, Lin({v: 1}, 0, scale))
            elif o == 'NOT':
                x = self.lit_of(k[0])
                if isinstance(x, bool):
                    if enforce and x:
                        raise RuntimeError(f'hard constraint {i} is false under the fixed decisions')
                    self.fold(i, 0.0 if x else 1.0)
                    continue
                if enforce:
                    self.m.Add(x == 0)
                self.put(i, x.Not())
            elif o in ('AND', 'OR'):
                lits = [self.lit_of(j) for j in k]
                fixed = [x for x in lits if isinstance(x, bool)]
                lits = [x for x in lits if not isinstance(x, bool)]
                if o == 'AND' and False in fixed or o == 'OR' and True in fixed:
                    self.fold(i, 0.0 if o == 'AND' else 1.0)
                    if enforce and o == 'AND':
                        raise RuntimeError(f'hard constraint {i} is false under the fixed decisions')
                    continue
                if not lits:
                    self.fold(i, 1.0 if o == 'AND' else 0.0)
                    if enforce and o == 'OR':
                        raise RuntimeError(f'hard constraint {i} is false under the fixed decisions')
                    continue
                if enforce:
                    if o == 'AND':
                        for x in lits:
                            self.m.Add(x == 1)
                    else:
                        self.m.AddBoolOr(lits)
                    continue
                b = self.m.NewBoolVar('')
                self.bounds[b] = (0, 1)
                if o == 'AND':
                    self.m.AddBoolAnd(lits).OnlyEnforceIf(b)
                    self.m.AddBoolOr([x.Not() for x in lits]).OnlyEnforceIf(b.Not())
                else:
                    self.m.AddBoolOr(lits).OnlyEnforceIf(b)
                    self.m.AddBoolAnd([x.Not() for x in lits]).OnlyEnforceIf(b.Not())
                self.put(i, b)
            elif o in ('LT', 'LEQ', 'GEQ', 'GT', 'EQ', 'NEQ'):
                a, b = self.lin_of(k[0]), self.lin_of(k[1])
                if not a.terms and not b.terms:
                    r = {'LT': a.const * b.scale < b.const * a.scale, 'LEQ': a.const * b.scale <= b.const * a.scale,
                         'GEQ': a.const * b.scale >= b.const * a.scale, 'GT': a.const * b.scale > b.const * a.scale,
                         'EQ': a.const * b.scale == b.const * a.scale,
                         'NEQ': a.const * b.scale != b.const * a.scale}[o]
                else:
                    r = self.compare(a, b, o, enforce)
                if isinstance(r, bool):
                    self.fold(i, float(r))
                    if enforce and not r:
                        raise RuntimeError(f'hard constraint {i} is false under the fixed decisions')
                else:
                    self.put(i, r)
            else:
                raise ValueError(f'operator {o} not supported')
            if enforce and i in self.sym and o in ('SUM', 'SUB', 'PROD', 'MAX', 'MIN'):
                self.m.Add(self.expr(self.lin_of(i)) != 0)
        for i in nodes:
            if i in g.constraint_set and i not in self.sym and not self.value(i):
                raise RuntimeError(f'hard constraint {i} ({g.constraint_names.get(i, "")}) is false')

    def product(self, parts: list[int], factor: Fraction) -> Lin:
        lins = [self.lin_of(j) for j in parts]
        current = lins[0]
        for nxt in lins[1:]:
            a = self.materialize(current) if len(current.terms) != 1 or current.const else current
            b = self.materialize(nxt) if len(nxt.terms) != 1 or nxt.const else nxt
            (va, ca), = a.terms.items()
            (vb, cb), = b.terms.items()
            lo_a, hi_a = self.bounds[va]
            lo_b, hi_b = self.bounds[vb]
            corners = [lo_a * lo_b, lo_a * hi_b, hi_a * lo_b, hi_a * hi_b]
            z = self.m.NewIntVar(min(corners), max(corners), '')
            self.bounds[z] = (min(corners), max(corners))
            self.m.AddMultiplicationEquality(z, [va, vb])
            current = Lin({z: ca * cb}, 0, a.scale * b.scale)
        return Lin({v: cc * factor.numerator for v, cc in current.terms.items()},
                   current.const * factor.numerator, current.scale * factor.denominator)


def solve_lex(graph: Graph, vals: list[float], free: set[int], assignment: set[int], seconds: float,
              workers: int, strict_levels: int = 8, log=print, floors: dict[str, float] | None = None) -> set[int] | None:
    """A lexicographically optimized assignment of the free decisions, or None when nothing better was found.

    The first `strict_levels` objectives are optimized one at a time; the remaining non-constant objectives together,
    as an unweighted sum. A strict level already at its floor (`floors`, or 0) is only held there, not solved, and
    time a level doesn't use passes to the next. The caller checks the full objective vector, so the unweighted tail
    can't accept a worse schedule."""
    t0 = time.monotonic()
    floors = floors or {}
    nodes = graph.dirty(free)
    tr = Translator(graph, vals, free, assignment)
    tr.translate(nodes)
    built = time.monotonic() - t0
    deadline = t0 + built + seconds
    levels = [(n, o) for n, o in zip(graph.objective_names, graph.objectives) if o in tr.sym]
    strict, rest = levels[:strict_levels], levels[strict_levels:]
    to_solve = []
    for name, o in strict:
        current = vals[o]
        e = tr.expr(tr.lin_of(o))
        if current <= floors.get(name, 0) + 1e-9:
            tr.m.Add(e <= round(current * tr.lin_of(o).scale))
        else:
            to_solve.append((name, o))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = workers
    best = None
    pending = len(to_solve) + (1 if rest else 0)
    for name, o in to_solve:
        e = tr.expr(tr.lin_of(o))
        tr.m.Minimize(e)
        solver.parameters.max_time_in_seconds = max(1.0, (deadline - time.monotonic()) / pending)
        pending -= 1
        status = solver.Solve(tr.m)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            log(f'    {name}: {solver.StatusName(status)}')
            rest = []
            break
        value = round(solver.ObjectiveValue())
        tr.m.Add(e <= value)
        best = {d: solver.Value(v) for d, v in tr.decision_var.items()}
        tr.m.ClearHints()
        for d, v in tr.decision_var.items():
            tr.m.AddHint(v, best[d])
    if rest:
        scale = 1
        for _, o in rest:
            scale = lcm(scale, tr.lin_of(o).scale)
        total = tr.add_lins([tr.lin_of(o).rescaled(scale) for _, o in rest], [1] * len(rest))
        tr.m.Minimize(tr.expr(total))
        solver.parameters.max_time_in_seconds = max(1.0, deadline - time.monotonic())
        status = solver.Solve(tr.m)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            best = {d: solver.Value(v) for d, v in tr.decision_var.items()}
    if best is None:
        return None
    log(f'    cp-sat: {len(nodes)} dirty expressions, {len(tr.decision_var)} free decisions, built {built:.0f}s, '
        f'total {time.monotonic() - t0:.0f}s')
    return {d for d in assignment if d not in free} | {d for d, v in best.items() if v}


def objective_vector(graph: Graph, vals: list[float]) -> list[float]:
    return [round(vals[o], 6) for o in graph.objectives]


def violated(graph: Graph, vals: list[float]) -> list[int]:
    return [c for c in graph.constraints if not vals[c]]
