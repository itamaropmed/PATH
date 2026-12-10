"""Optional Rust proposal generation; independent original validation remains in Python."""

from __future__ import annotations

import hashlib
import math
import os
import shutil
from pathlib import Path

from .errors import ConfigurationError, ValidationError
from .models import SolutionProposal, fingerprint
from .native_process import json_request


def find_discrete_native(executable=None):
    chosen = executable or os.environ.get("PATHOPT_DISCRETE_BIN") or shutil.which("pathopt-discrete")
    if chosen is None:
        return None
    path = Path(chosen).resolve()
    if not path.is_file():
        raise ConfigurationError("native discrete executable is missing")
    return str(path)


class NativeDiscreteGenerator:
    cooperative = True

    def __init__(self, instance, built, common, executable, *, slice_s=None):
        if instance.family not in ("flp", "car", "social"):
            raise ConfigurationError("native discrete generation supports flp, car and social")
        if slice_s is not None and (
            type(slice_s) not in (int, float) or not math.isfinite(slice_s) or slice_s <= 0
        ):
            raise ConfigurationError("native slice must be None (budget-aware) or finite and positive")
        self.instance = instance.model_copy(deep=True)
        self.built, self.common = built, common
        self.executable = find_discrete_native(executable)
        if self.executable is None:
            raise ConfigurationError("build pathopt-discrete and supply executable or PATHOPT_DISCRETE_BIN")
        self.slice_s = slice_s
        self.binary_sha256 = hashlib.sha256(Path(self.executable).read_bytes()).hexdigest()
        self.instance_fingerprint = fingerprint(instance.model_dump(mode="json"))
        self.calls = self.moves = self.restarts = self.tie_updates = 0
        self.best_native_objective = None

    def checkpoint_state(self):
        return dict(
            schema_version=1,
            instance=self.instance_fingerprint,
            binary=self.binary_sha256,
            slice_s=self.slice_s,
            calls=self.calls,
            moves=self.moves,
            restarts=self.restarts,
            tie_updates=self.tie_updates,
            best_native_objective=self.best_native_objective,
        )

    def restore_state(self, state):
        if (
            type(state.get("schema_version")) is not int
            or state.get("schema_version") != 1
            or state.get("instance") != self.instance_fingerprint
            or state.get("binary") != self.binary_sha256
            or "slice_s" not in state
            or state["slice_s"] != self.slice_s
            or any(
                type(state.get(k)) is not int or state[k] < 0
                for k in ("calls", "moves", "restarts", "tie_updates")
            )
        ):
            raise ConfigurationError("incompatible or corrupt native discrete checkpoint")
        if state.get("best_native_objective") is not None and (
            type(state["best_native_objective"]) is not int or state["best_native_objective"] < 0
        ):
            raise ConfigurationError("invalid native objective checkpoint")
        self.best_native_objective = state.get("best_native_objective")
        self.calls, self.moves, self.restarts, self.tie_updates = (
            state[k] for k in ("calls", "moves", "restarts", "tie_updates")
        )

    @property
    def diagnostics(self):
        return dict(
            calls=self.calls,
            moves=self.moves,
            restarts=self.restarts,
            tie_updates=self.tie_updates,
            best_native_objective=self.best_native_objective,
            binary_sha256=self.binary_sha256,
            slice_policy="budget_fraction" if self.slice_s is None else "fixed_cap",
            slice_s=self.slice_s,
        )

    def slice_milliseconds(self, remaining):
        # Retain 35% of the supplied child slice for exchange/validation/admission.
        # First observe a short warm-start search; later slices can explore longer.
        # The one-second cap keeps progress observations and cancellation bounded.
        cap = (0.15 if self.calls <= 1 else 1.0) if self.slice_s is None else self.slice_s
        return max(1, int(min(cap, remaining * 0.65) * 1000))

    def generate(self, ctx, budget):
        names = [v["name"] for v in ctx.adapter.data["variables"]]
        warm = self.common
        if ctx.incumbent:
            point = ctx.adapter.reconstruct(ctx.problem, ctx.incumbent)
            warm = self.built.decode(dict(zip(names, point)))
        if warm is None or budget.remaining < 0.03:
            return
        self.instance.evaluate(warm)
        instance = dict(self.instance.model_dump(mode="json"), family=self.instance.family)
        supplied = warm if self.instance.family == "social" else [warm]
        self.calls += 1
        result = json_request(
            self.executable,
            dict(
                schema_version=1,
                instance=instance,
                solution=supplied,
                workers=budget.workers,
                seed=ctx.rng.getrandbits(64),
                time_limit_ms=self.slice_milliseconds(budget.remaining),
                move_limit=100_000_000,
            ),
            budget,
        )
        if (
            type(result.get("schema_version")) is not int
            or result["schema_version"] != 1
            or type(result.get("workers")) is not int
            or result["workers"] != budget.workers
            or result.get("proof_scope") != "none"
            or type(result.get("objective")) is not int
            or any(
                type(result.get(k)) is not int or result[k] < 0
                for k in ("moves", "restarts", "tie_updates", "elapsed_ms")
            )
        ):
            raise ValidationError("invalid native discrete response metadata")
        wire = result.get("solution")
        if not isinstance(wire, list) or (self.instance.family != "social" and len(wire) != 1):
            raise ValidationError("invalid native discrete solution shape")
        solution = wire if self.instance.family == "social" else wire[0]
        actual = self.instance.evaluate(solution)
        if actual != result["objective"] or actual > self.instance.evaluate(warm):
            raise ValidationError("native discrete objective disagrees with original validation")
        encoded = self.built.encode(solution)
        self.moves += result["moves"]
        self.restarts += result["restarts"]
        self.tie_updates += result["tie_updates"]
        self.best_native_objective = (
            actual if self.best_native_objective is None else min(actual, self.best_native_objective)
        )
        yield SolutionProposal(paths=ctx.adapter.split([encoded[n] for n in names]))
