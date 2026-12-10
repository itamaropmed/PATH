"""Optional Rust proposal generation; independent original validation remains in Python."""

from __future__ import annotations

import copy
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

    def __init__(self, instance, built, common, executable, *, slice_s=None, continuation=None):
        if instance.family not in ("flp", "car", "social"):
            raise ConfigurationError("native discrete generation supports flp, car and social")
        if slice_s is not None and (
            type(slice_s) not in (int, float) or not math.isfinite(slice_s) or slice_s <= 0
        ):
            raise ConfigurationError("native slice must be None (budget-aware) or finite and positive")
        if continuation is not None and type(continuation) is not bool:
            raise ConfigurationError("continuation must be Boolean or None")
        supported = instance.family in ("car", "social")
        if continuation is True and not supported:
            raise ConfigurationError("continuation is not implemented for this native family")
        self.continuation_supported = supported
        self.continuation_enabled = False if continuation is None else continuation
        self.continuation = None
        self.resumed_calls = self.native_elapsed_ms = self.native_requested_ms = self.continuation_resets = 0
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
            schema_version=2,
            continuation_enabled=self.continuation_enabled,
            continuation=copy.deepcopy(self.continuation),
            resumed_calls=self.resumed_calls,
            native_elapsed_ms=self.native_elapsed_ms,
            native_requested_ms=self.native_requested_ms,
            continuation_resets=self.continuation_resets,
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
            or state.get("schema_version") != 2
            or state.get("instance") != self.instance_fingerprint
            or state.get("binary") != self.binary_sha256
            or "slice_s" not in state
            or state["slice_s"] != self.slice_s
            or any(
                type(state.get(k)) is not int or state[k] < 0
                for k in (
                    "calls",
                    "moves",
                    "restarts",
                    "tie_updates",
                    "resumed_calls",
                    "native_elapsed_ms",
                    "native_requested_ms",
                    "continuation_resets",
                )
            )
        ):
            raise ConfigurationError("incompatible or corrupt native discrete checkpoint")
        if state.get("best_native_objective") is not None and (
            type(state["best_native_objective"]) is not int or state["best_native_objective"] < 0
        ):
            raise ConfigurationError("invalid native objective checkpoint")
        if (
            state.get("continuation_enabled") is not self.continuation_enabled
            or "continuation" not in state
            or state["resumed_calls"] > state["calls"]
            or state["continuation_resets"] > state["calls"]
        ):
            raise ConfigurationError("incompatible continuation checkpoint policy")
        try:
            restored = self.validate_continuation(state["continuation"])
        except (ValidationError, TypeError, KeyError, ValueError) as exc:
            raise ConfigurationError("invalid continuation checkpoint: " + str(exc)) from exc
        self.continuation = restored
        self.resumed_calls, self.native_elapsed_ms, self.native_requested_ms, self.continuation_resets = (
            state[k]
            for k in ("resumed_calls", "native_elapsed_ms", "native_requested_ms", "continuation_resets")
        )
        self.best_native_objective = state.get("best_native_objective")
        self.calls, self.moves, self.restarts, self.tie_updates = (
            state[k] for k in ("calls", "moves", "restarts", "tie_updates")
        )

    @property
    def diagnostics(self):
        return dict(
            continuation_enabled=self.continuation_enabled,
            continuation_supported=self.continuation_supported,
            retained_workers=len(self.continuation["workers"]) if self.continuation else 0,
            resumed_calls=self.resumed_calls,
            native_elapsed_ms=self.native_elapsed_ms,
            native_requested_ms=self.native_requested_ms,
            continuation_resets=self.continuation_resets,
            calls=self.calls,
            moves=self.moves,
            restarts=self.restarts,
            tie_updates=self.tie_updates,
            best_native_objective=self.best_native_objective,
            binary_sha256=self.binary_sha256,
            slice_policy="budget_fraction" if self.slice_s is None else "fixed_cap",
            slice_s=self.slice_s,
        )

    def validate_continuation(self, value, budget=None):
        if value is None:
            return None
        expected = dict(self.instance.model_dump(mode="json"), family=self.instance.family)
        if (
            not self.continuation_enabled
            or not isinstance(value, dict)
            or set(value) != {"schema_version", "instance", "workers"}
            or type(value["schema_version"]) is not int
            or value["schema_version"] != 1
            or value["instance"] != expected
            or fingerprint(value["instance"]) != fingerprint(expected)
            or not isinstance(value["workers"], list)
            or not 1 <= len(value["workers"]) <= 128
        ):
            raise ValidationError("invalid native continuation binding")
        for worker in value["workers"]:
            if budget:
                budget.check()
            if (
                not isinstance(worker, dict)
                or set(worker) != {"solution", "rng_state", "stale", "iterations", "local_best"}
                or any(type(worker[k]) is not int for k in ("rng_state", "stale", "iterations", "local_best"))
                or not 0 < worker["rng_state"] < 2**64
                or not 0 <= worker["iterations"] <= 10**12
                or not 0 <= worker["stale"] <= (8000 if self.instance.family == "car" else 4000)
            ):
                raise ValidationError("invalid native worker trajectory")
            wire = worker["solution"]
            if not isinstance(wire, list) or (self.instance.family == "car" and len(wire) != 1):
                raise ValidationError("invalid continuation solution shape")
            score = self.instance.evaluate(wire[0] if self.instance.family == "car" else wire)
            if not 0 <= worker["local_best"] <= score:
                raise ValidationError("invalid continuation local objective")
        return copy.deepcopy(value)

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
        provided = self.continuation
        reset = bool(provided and len(provided["workers"]) != budget.workers)
        if reset:
            provided = None
        self.calls += 1
        requested_ms = self.slice_milliseconds(budget.remaining)
        protocol = 2 if self.continuation_enabled else 1
        payload = dict(
            schema_version=protocol,
            instance=instance,
            solution=supplied,
            workers=budget.workers,
            seed=ctx.rng.getrandbits(64),
            time_limit_ms=requested_ms,
            move_limit=100_000_000,
        )
        if self.continuation_enabled:
            payload["continuation"] = provided
        result = json_request(
            self.executable,
            payload,
            budget,
        )
        if (
            type(result.get("schema_version")) is not int
            or result["schema_version"] != protocol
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
        continued = None
        if self.continuation_enabled:
            if "continuation" not in result or result["continuation"] is None:
                raise ValidationError("native continuation missing from protocol 2 response")
            continued = self.validate_continuation(result["continuation"], budget)
            if len(continued["workers"]) != budget.workers:
                raise ValidationError("native continuation worker allowance changed")
        self.continuation = continued
        self.resumed_calls += int(provided is not None)
        self.continuation_resets += int(reset)
        self.native_elapsed_ms += result["elapsed_ms"]
        self.native_requested_ms += requested_ms
        encoded = self.built.encode(solution)
        self.moves += result["moves"]
        self.restarts += result["restarts"]
        self.tie_updates += result["tie_updates"]
        self.best_native_objective = (
            actual if self.best_native_objective is None else min(actual, self.best_native_objective)
        )
        yield SolutionProposal(paths=ctx.adapter.split([encoded[n] for n in names]))
