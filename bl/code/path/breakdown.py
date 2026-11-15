"""Production's weighted objective of a fixed BL schedule, split by objective term.

Usage: python -m path.breakdown INPUT SCHEDULE_JSON [--seconds S] [--workers W]

SCHEDULE_JSON is a list of sessions {cand_id, start, duration, provider, attendees} (PATH's schedule.json).
Every candidate is fixed in a fresh production model of INPUT; the remaining free variables (rest-shift
placement, auxiliaries) are solved for the weighted objective. Prints the total, each term's weighted value,
the billable-day count, and how many sessions did not match a candidate of the current model.
"""

from __future__ import annotations

import argparse
import json

from ortools.sat.python import cp_model

from rehabilitation_allocation.rehab_cpsat.model import objective as om

CAPTURED: dict[str, object] = {}


def _capture(name: str, pick=lambda result: result):
    original = getattr(om, name)

    def wrapped(*args, **kwargs):
        result = original(*args, **kwargs)
        CAPTURED[name] = pick(result)
        return result

    setattr(om, name, wrapped)


for _name in ('group_shortfall_terms', '_gap_penalty_terms', '_duration_pref_terms', '_prefer_last_terms',
              '_provider_pref_terms', 'optional_attendee_terms', 'group_optional_provider_terms',
              '_prefer_not_with_terms', 'per_session_between_terms', 'soft_time_preference_miss_terms',
              'daily_goal_shortfall_terms', 'billable_day_literals'):
    _capture(_name)
_capture('_unfulfilled_terms', lambda result: result[0])

from path.core import Session, load_instance  # noqa: E402  (after the objective hooks)
from path.prod import full_model  # noqa: E402


def term_values(solver: cp_model.CpSolver, weights, sched) -> dict[str, float]:
    def total(name):
        terms = CAPTURED.get(name)
        if terms is None:
            return 0.0
        if isinstance(terms, dict):
            terms = list(terms.values())
        return float(sum(solver.Value(t) for t in terms))

    billable = CAPTURED.get('billable_day_literals') or {}
    n_billable = sum(solver.Value(v) for v in billable.values())
    return {
        'unfulfilled_sessions': total('_unfulfilled_terms'),
        'group_seat_shortfall': total('group_shortfall_terms'),
        'non_billable_days': weights.billable_penalty * (len(billable) - n_billable),
        'gaps': weights.gap_penalty * total('_gap_penalty_terms'),
        'durations': weights.duration_pref * total('_duration_pref_terms'),
        'prefer_last': weights.last_in_day_penalty * total('_prefer_last_terms'),
        'provider_choice': total('_provider_pref_terms'),
        'optional_attendance': om.optional_attendance_penalty(weights)
        * (total('optional_attendee_terms') + total('group_optional_provider_terms')),
        'prefer_not_with': weights.prefer_not_with_penalty * total('_prefer_not_with_terms'),
        'per_session_between': weights.per_session_between_penalty * total('per_session_between_terms'),
        'time_preferences': total('soft_time_preference_miss_terms'),
        'daily_goal': sched.daily_goal_penalty * total('daily_goal_shortfall_terms'),
        '_billable_days': n_billable,
        '_billable_literals': len(billable),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('schedule')
    ap.add_argument('--seconds', type=float, default=120)
    ap.add_argument('--workers', type=int, default=8)
    a = ap.parse_args()

    inst = load_instance(a.input)
    CAPTURED.clear()
    fm = full_model(inst)
    sessions = [Session(s['cand_id'], s['start'], s['duration'], s.get('provider'), tuple(s.get('attendees') or ()))
                for s in json.load(open(a.schedule))]
    known = [s for s in sessions if s.cand_id in fm.var_index]
    chosen = {s.cand_id: s for s in known}
    proto = fm.built.model.Proto()

    def fix(i: int, v: int) -> None:
        dom = proto.variables[i].domain
        dom.clear()
        dom.extend([v, v])

    for cid, idx in fm.var_index.items():
        s = chosen.get(cid)
        fix(idx['present'], 1 if s else 0)
        if s is None:
            continue
        fix(idx['start'], s.start)
        fix(idx['duration'], s.duration)
        if 'provider' in idx and s.provider is not None:
            fix(idx['provider'], inst.sched.providers[s.provider].index)
        for pid, ai in idx['attend'].items():
            fix(ai, int(pid in s.attendees))
    fm.built.model.Minimize(fm.objective)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = a.workers
    solver.parameters.max_time_in_seconds = a.seconds
    status = solver.Solve(fm.built.model)
    out = {'status': solver.StatusName(status), 'sessions': len(sessions), 'unknown_sessions': len(sessions) - len(known)}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        out['objective'] = solver.ObjectiveValue()
        parts = term_values(solver, inst.weights, inst.sched)
        named = sum(v for k, v in parts.items() if not k.startswith('_'))
        out['terms'] = parts
        out['other_terms'] = out['objective'] - named
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
