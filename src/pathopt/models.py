from __future__ import annotations

import hashlib
import json
import math
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .errors import ConfigurationError


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class KPISpec(Spec):
    id: str = Field(min_length=1)
    role: Literal["gain", "penalty", "report"] = "gain"
    unit: str = "units"
    scale: float = Field(default=1, gt=0)
    scope: Literal["path", "global"] = "path"
    plugin: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class ObjectivePhase(Spec):
    id: str
    weights: dict[str, float]

    @field_validator("weights")
    @classmethod
    def nonnegative(cls, values):
        if any(not math.isfinite(v) or v < 0 for v in values.values()):
            raise ValueError("weights must be finite and nonnegative")
        return values


class ObjectiveSpec(Spec):
    kpis: tuple[KPISpec, ...]
    weights: dict[str, float] | float | None = None
    phases: tuple[ObjectivePhase, ...] = ()
    constant: float = 0

    @model_validator(mode="after")
    def valid(self):
        ids = [k.id for k in self.kpis]
        if len(ids) != len(set(ids)):
            raise ValueError("KPI ids must be unique")
        priced = {k.id for k in self.kpis if k.role != "report"}
        weights = self.weights
        if isinstance(weights, (int, float)):
            if len(priced) != 1:
                raise ValueError("scalar lambda requires exactly one priced KPI")
            weights = {next(iter(priced)): float(weights)}
        if weights is None:
            weights = {k: 1.0 for k in priced} if not self.phases else {}
        for mapping in [weights, *(p.weights for p in self.phases)]:
            if not set(mapping) <= priced:
                raise ValueError("objective weights reference unknown or reporting-only KPIs")
            if any(not math.isfinite(v) or v < 0 for v in mapping.values()):
                raise ValueError("weights must be finite and nonnegative")
        if len({p.id for p in self.phases}) != len(self.phases):
            raise ValueError("phase ids must be unique")
        if not any(weights.values()) and not any(any(p.weights.values()) for p in self.phases):
            raise ValueError("at least one nonzero objective weight is required")
        object.__setattr__(self, "weights", weights)
        return self

    @property
    def stages(self) -> tuple[ObjectivePhase, ...]:
        tail = (ObjectivePhase(id="weighted", weights=self.weights),) if any(self.weights.values()) else ()
        if tail and any(p.id == "weighted" for p in self.phases):
            raise ConfigurationError("'weighted' phase id is reserved when final weights are present")
        return self.phases + tail


class ConstraintSpec(Spec):
    id: str
    plugin: str
    kind: Literal["hard", "soft"] = "hard"
    scope: Literal["path", "global"] = "global"
    parameters: dict[str, Any] = Field(default_factory=dict)
    metric: str | None = None
    version: str = "1"
    parameterization: Literal["policy", "instance"] = "policy"

    @model_validator(mode="after")
    def soft_metric(self):
        if self.kind == "soft" and not self.metric:
            raise ValueError("soft constraints require an explicit violation KPI")
        return self


class PathCandidate(Spec):
    partition: str
    tasks: tuple[str, ...] = ()
    usage: dict[str, int] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    source: str = "user"
    revision: str = ""

    @field_validator("usage")
    @classmethod
    def nonnegative_usage(cls, value):
        if any(v < 0 for v in value.values()):
            raise ValueError("resource usage must be nonnegative")
        return value

    @model_validator(mode="after")
    def json_payload(self):
        canonical(self.payload)
        if len(self.tasks) != len(set(self.tasks)):
            raise ValueError("tasks must not repeat inside a candidate")
        return self

    @property
    def signature(self) -> str:
        return fingerprint(
            {"partition": self.partition, "tasks": self.tasks, "usage": self.usage, "payload": self.payload}
        )

    @property
    def id(self) -> str:
        return self.signature


class SolutionProposal(Spec):
    """A generator's complete solution suggestion; always independently validated."""

    paths: tuple[PathCandidate, ...] = Field(min_length=1)


class ProblemSpec(Spec):
    schema_version: Literal["1.0"] = "1.0"
    id: str
    family: str
    adapter: str = "finite"
    adapter_version: str = "1"
    partitions: tuple[str, ...] = Field(min_length=1)
    objective: ObjectiveSpec
    constraints: tuple[ConstraintSpec, ...] = ()
    data: dict[str, Any] = Field(default_factory=dict)
    features: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def identifiers(self):
        if len(self.partitions) != len(set(self.partitions)):
            raise ValueError("partition ids must be unique")
        if len({c.id for c in self.constraints}) != len(self.constraints):
            raise ValueError("constraint ids must be unique")
        kpis = {k.id: k for k in self.objective.kpis}
        soft = [c.metric for c in self.constraints if c.kind == "soft"]
        if len(soft) != len(set(soft)):
            raise ValueError("soft constraints must have distinct violation KPI ids")
        for c in self.constraints:
            if c.kind == "soft" and (
                c.metric not in kpis or kpis[c.metric].scope != "global" or kpis[c.metric].role != "penalty"
            ):
                raise ValueError("soft-constraint metric must be a global penalty KPI")
        canonical(self.data)
        return self

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.model_dump(mode="json"))

    @property
    def semantics(self) -> str:
        return fingerprint(
            {
                "schema": self.schema_version,
                "family": self.family,
                "adapter": [self.adapter, self.adapter_version],
                "model_contract": self.data.get("model_contract"),
                "objective": self.objective.model_dump(mode="json"),
                "constraints": sorted(
                    {
                        canonical(c.model_dump(mode="json"))
                        if c.parameterization == "policy"
                        else canonical(
                            {
                                "plugin": c.plugin,
                                "version": c.version,
                                "kind": c.kind,
                                "scope": c.scope,
                                "metric": c.metric,
                                "parameter_keys": sorted(c.parameters),
                            }
                        )
                        for c in self.constraints
                    }
                ),
            }
        )


class PluginSpec(Spec):
    name: str
    version: str = "1"
    execution: Literal["auto", "process", "inline"] = "auto"
    parameters: dict[str, Any] = Field(default_factory=dict)


class SolveConfig(Spec):
    schema_version: Literal["1.0"] = "1.0"
    time_limit_s: float = Field(default=10, gt=0)
    alpha: int = Field(default=1000, gt=0)
    per_partition_limit: int | None = Field(default=None, gt=0)
    generators: tuple[PluginSpec, ...] = (PluginSpec(name="cpsat_lns"),)
    selector: PluginSpec = PluginSpec(name="cpsat")
    checkpoint_interval_s: float = Field(default=0.25, gt=0)
    selection_fraction: float = Field(default=0.3, gt=0, lt=1)
    validation_reserve_fraction: float = Field(default=0.05, ge=0, lt=0.5)
    workers: int = Field(default=1, ge=1)
    seed: int = 0
    checkpoint_path: str | None = None
    max_trace_events: int = Field(default=10000, ge=1)
    capture_hypergraph: bool = False
    scheduler: Literal["checkpointed", "asynchronous"] = "checkpointed"
    master_workers: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def usable(self):
        if not self.generators:
            raise ValueError("at least one generator is required")
        if self.scheduler == "asynchronous" and (
            self.workers < 3 or self.master_workers is not None and self.master_workers > self.workers - 2
        ):
            raise ValueError(
                "asynchronous scheduling reserves workers for generation, master and orchestration"
            )
        return self


class Status(StrEnum):
    FEASIBLE = "FEASIBLE"
    NO_FEASIBLE_SOLUTION = "NO_FEASIBLE_SOLUTION"
    INFEASIBLE_RESTRICTED_BANK = "INFEASIBLE_RESTRICTED_BANK"
    CANCELLED = "CANCELLED"
    ERROR = "ERROR"


class ObjectiveReport(Spec):
    raw: dict[str, float]
    contributions: dict[str, float]
    constant: float
    value: float
    phase_values: tuple[float, ...]


class SelectionResult(Spec):
    selected: tuple[PathCandidate, ...] = ()
    status: str = "UNKNOWN"
    phase_optimal: tuple[bool, ...] = ()
    bound: float | None = None
    proof_scope: Literal["bank", "global", "none"] = "none"


class ProgressEvent(Spec):
    elapsed_s: float
    active_alpha: int
    generated: int
    objective: float | None = None
    phase_values: tuple[float, ...] = ()
    selector_status: str = "UNKNOWN"
    phase_optimal: tuple[bool, ...] = ()


class SolveResult(Spec):
    status: Status
    selected: tuple[PathCandidate, ...] = ()
    solution: Any = None
    objective: ObjectiveReport | None = None
    elapsed_s: float = 0
    bank_counts: dict[str, int] = Field(default_factory=dict)
    trace: tuple[ProgressEvent, ...] = ()
    phase_optimal: tuple[bool, ...] = ()
    proof_scope: Literal["bank", "global", "none"] = "none"
    bound: float | None = None
    errors: tuple[str, ...] = ()
    stop_reason: str = "deadline"
    fingerprint: str = ""
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    hypergraph: dict[str, Any] | None = None
