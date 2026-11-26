"""Explicit, reusable tabular input contracts; business rules are never inferred from columns."""

from __future__ import annotations

import copy
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import Field, model_validator

from .errors import ConfigurationError
from .models import ProblemSpec, Spec, canonical, fingerprint


class FieldMap(Spec):
    source: str
    kind: Literal["string", "integer", "number", "boolean", "json"] = "string"
    required: bool = True
    default: Any = None

    def convert(self, value):
        if value is None:
            if self.required:
                raise ValueError("missing required value")
            if self.default is None:
                return None
            value = copy.deepcopy(self.default)
        if self.kind == "string":
            if not isinstance(value, (str, int)) or isinstance(value, bool) or str(value) == "":
                raise ValueError("expected nonempty identifier/text")
            return str(value)
        if self.kind == "integer":
            if type(value) not in (str, int, float):
                raise ValueError("expected an integer or canonical integer text")
            n = int(value)
            if isinstance(value, float) and n != value:
                raise ValueError("fractional integer")
            if isinstance(value, str) and str(n) != value.strip():
                raise ValueError("integer text must be canonical")
            return n
        if self.kind == "number":
            if isinstance(value, bool):
                raise ValueError("boolean is not a number")
            n = float(value)
            if not math.isfinite(n):
                raise ValueError("nonfinite number")
            return n
        if self.kind == "boolean":
            if type(value) is not bool:
                raise ValueError("boolean requires an explicit upstream conversion")
            return value
        canonical(value)
        return copy.deepcopy(value)


class Reference(Spec):
    table: str
    field: str = "id"


class TableMap(Spec):
    source: str
    fields: dict[str, FieldMap]
    key: tuple[str, ...] = ("id",)
    ignored_columns: tuple[str, ...] = ()
    references: dict[str, Reference] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid(self):
        if not self.key or not set(self.key) <= set(self.fields):
            raise ValueError("table key must reference mapped fields")
        if not set(self.references) <= set(self.fields):
            raise ValueError("references must use mapped fields")
        sources = [f.source for f in self.fields.values()]
        if len(set(sources)) != len(sources) or set(sources).intersection(self.ignored_columns):
            raise ValueError("source columns must be mapped once or explicitly ignored")
        return self


class DataIssue(Spec):
    table: str
    row: int | None = None
    field: str | None = None
    code: str


class MappingResult(Spec):
    tables: dict[str, tuple[dict[str, Any], ...]]
    issues: tuple[DataIssue, ...] = ()
    accepted: dict[str, int]
    rejected: dict[str, int]

    def require_valid(self):
        if self.issues:
            codes = sorted({i.code for i in self.issues})
            raise ConfigurationError("input contract failed: " + ", ".join(codes))
        return self.tables


class DataContract(Spec):
    version: str = "1"
    tables: dict[str, TableMap]

    @model_validator(mode="after")
    def valid(self):
        if not self.tables or len({t.source for t in self.tables.values()}) != len(self.tables):
            raise ValueError("tables must have distinct source names")
        for table in self.tables.values():
            for ref in table.references.values():
                if ref.table not in self.tables or ref.field not in self.tables[ref.table].fields:
                    raise ValueError("reference target must be a mapped table field")
                if self.tables[ref.table].key != (ref.field,):
                    raise ValueError("references require a unique single-field target key")
        return self

    def bind(self, problem, decomposition, *, policy_version):
        """Attach mapping/decomposition/policy identity to profile compatibility semantics."""
        if not isinstance(policy_version, str) or not policy_version.strip():
            raise ConfigurationError("policy_version must be explicit and nonempty")
        data = copy.deepcopy(problem.data)
        data["model_contract"] = {
            "mapping": fingerprint(self.model_dump(mode="json")),
            "decomposition": decomposition.model_dump(mode="json"),
            "policy_version": policy_version,
        }
        value = problem.model_dump(mode="json")
        value["data"] = data
        return ProblemSpec.model_validate(value)

    def map(self, data: Mapping[str, Sequence[Mapping[str, Any]]]) -> MappingResult:
        """Return diagnostics without row values. require_valid() is the solve admission gate."""
        out, origins, issues, accepted, rejected = {}, {}, [], {}, {}
        for extra in set(data) - {t.source for t in self.tables.values()}:
            issues.append(DataIssue(table=str(extra), code="unknown_table"))
        for name, table in self.tables.items():
            rows = data.get(table.source)
            out[name], origins[name] = [], []
            accepted[name] = rejected[name] = 0
            if rows is None or not isinstance(rows, (list, tuple)):
                issues.append(DataIssue(table=name, code="missing_or_invalid_table"))
                continue
            seen = set()
            allowed = {f.source for f in table.fields.values()} | set(table.ignored_columns)
            for index, raw in enumerate(rows):
                start = len(issues)
                record = {}
                if not isinstance(raw, Mapping):
                    issues.append(DataIssue(table=name, row=index, code="invalid_row"))
                else:
                    for extra in set(raw) - allowed:
                        issues.append(
                            DataIssue(table=name, row=index, field=str(extra), code="unknown_column")
                        )
                    for target, mapping in table.fields.items():
                        try:
                            record[target] = mapping.convert(raw.get(mapping.source))
                        except ValueError, TypeError, OverflowError:
                            issues.append(
                                DataIssue(table=name, row=index, field=target, code="invalid_value")
                            )
                if len(issues) == start:
                    key = canonical([record[k] for k in table.key])
                    if key in seen:
                        issues.append(DataIssue(table=name, row=index, code="duplicate_key"))
                    else:
                        seen.add(key)
                        out[name].append(record)
                        origins[name].append(index)
                if len(issues) != start:
                    rejected[name] += 1
            accepted[name] = len(out[name])
        # Reference failures leave the mapped records available for inspection, but block require_valid().
        for name, table in self.tables.items():
            for field, ref in table.references.items():
                targets = {canonical(row[ref.field]) for row in out[ref.table]}
                for row, index in zip(out[name], origins[name]):
                    if row[field] is not None and canonical(row[field]) not in targets:
                        issues.append(DataIssue(table=name, row=index, field=field, code="missing_reference"))
        return MappingResult(
            tables={k: tuple(v) for k, v in out.items()},
            issues=tuple(issues),
            accepted=accepted,
            rejected=rejected,
        )


class DecompositionSpec(Spec):
    """Explicit partitioning: e.g. (patient, day) versus (patient, week)."""

    keys: tuple[str, ...] = Field(min_length=1)
    version: str = "1"

    def partition(self, records):
        groups = defaultdict(list)
        for index, record in enumerate(records):
            if any(k not in record or record[k] is None for k in self.keys):
                raise ConfigurationError(f"record {index} lacks a decomposition key")
            # JSON encoding avoids ambiguous IDs such as patient IDs containing '@'.
            key = canonical([record[k] for k in self.keys])
            groups[key].append(copy.deepcopy(record))
        return {k: tuple(v) for k, v in groups.items()}
