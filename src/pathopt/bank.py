from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable

from .errors import ConfigurationError, ValidationError
from .evaluation import normalize_rank
from .models import PathCandidate


class PathBank:
    """Bounded unique bank; coverage and incumbent paths are protected during eviction."""

    def __init__(self, partitions: Iterable[str], alpha: int, per_partition_limit: int | None = None):
        self.partitions = tuple(partitions)
        if alpha < len(self.partitions):
            raise ConfigurationError("alpha cannot cover every required partition")
        if per_partition_limit is not None and per_partition_limit < 1:
            raise ConfigurationError("per_partition_limit must be positive")
        self.alpha, self.per_partition_limit = alpha, per_partition_limit
        self._paths: dict[str, PathCandidate] = {}
        self._protected: set[str] = set()
        self._scores: dict[str, tuple[float, ...]] = {}
        self.counts = Counter(generated=0, rejected=0, duplicate=0, admitted=0, evicted=0)

    @property
    def candidates(self) -> tuple[PathCandidate, ...]:
        return tuple(p.model_copy(deep=True) for p in self._paths.values())

    @property
    def candidate_ids(self) -> tuple[str, ...]:
        """Stable admission-order IDs without copying candidate payloads."""
        return tuple(self._paths)

    @property
    def active(self) -> int:
        return len(self._paths)

    def protect(self, paths: Iterable[PathCandidate]):
        protected = {p.id: p for p in paths}
        per = Counter(p.partition for p in protected.values())
        if set(per) - set(self.partitions):
            raise ConfigurationError("protected paths contain an unknown partition")
        minimum = len(protected) + len(set(self.partitions) - set(per))
        if minimum > self.alpha:
            raise ConfigurationError("alpha cannot accommodate protected paths and partition coverage")
        if self.per_partition_limit and any(n > self.per_partition_limit for n in per.values()):
            raise ConfigurationError("protected paths exceed per-partition limit")
        self._protected = set(protected)

    def admit(self, path: PathCandidate, validate: Callable, score: Callable) -> bool:
        """Admit atomically; callbacks own copies and must not rewrite candidate decisions."""
        self.counts["generated"] += 1
        try:
            p = PathCandidate.model_validate(path.model_dump(mode="json"))
            before = p.model_dump(mode="json")
            if p.partition not in self.partitions:
                self.counts["rejected"] += 1
                return False
            valid = validate(p)
            if p.model_dump(mode="json") != before:
                raise ValidationError("validator mutated a candidate")
            if not valid:
                self.counts["rejected"] += 1
                return False
            key = p.signature
            if key in self._paths:
                self.counts["duplicate"] += 1
                return False
            rank = normalize_rank(score(p))
            if p.model_dump(mode="json") != before:
                raise ValidationError("scorer mutated a candidate")
            if self._scores and len(rank) != len(next(iter(self._scores.values()))):
                raise ValidationError("candidate rank dimensions changed within the bank")
            paths, scores = dict(self._paths), dict(self._scores)
            # Never retain references handed to user callbacks.
            paths[key], scores[key] = p.model_copy(deep=True), rank
            while True:
                per = Counter(v.partition for v in paths.values())
                excessive = {
                    k for k, n in per.items() if self.per_partition_limit and n > self.per_partition_limit
                }
                if not excessive and len(paths) <= self.alpha:
                    break
                removable = [
                    k
                    for k, v in paths.items()
                    if k not in self._protected
                    and per[v.partition] > 1
                    and (not excessive or v.partition in excessive)
                ]
                if not removable:
                    self.counts["rejected"] += 1
                    return False
                victim = min(removable, key=lambda k: (scores[k], k))
                paths.pop(victim)
                scores.pop(victim)
            if key not in paths:
                self.counts["rejected"] += 1
                return False
        except Exception:
            self.counts["rejected"] += 1
            raise
        self.counts["evicted"] += len(set(self._paths) - set(paths))
        self._paths, self._scores = paths, scores
        self.counts["admitted"] += 1
        return True

    def admit_solution(self, paths, validate, score):
        """Atomically retain a full validated proposal, replacing old protection only on success.

        Full global feasibility/objective validation belongs to the caller. This
        method owns copies, enforces exact partition coverage, and rolls back all
        candidate/counter/protection changes on any failed admission.
        """
        paths = tuple(p.model_copy(deep=True) for p in paths)
        if Counter(p.partition for p in paths) != Counter(self.partitions):
            raise ValidationError("solution proposal must cover each partition exactly once")
        temporary = PathBank(self.partitions, self.alpha, self.per_partition_limit)
        temporary._paths = {k: p.model_copy(deep=True) for k, p in self._paths.items()}
        temporary._scores = dict(self._scores)
        temporary.counts = self.counts.copy()
        temporary.protect(paths)
        for p in paths:
            old = temporary._paths.get(p.id)
            if old is not None and old.model_dump(exclude={"source", "revision"}) != p.model_dump(
                exclude={"source", "revision"}
            ):
                raise ValidationError("proposal conflicts with existing candidate data")
            duplicates_before = temporary.counts["duplicate"]
            admitted = temporary.admit(p, validate, score)
            if not admitted and temporary.counts["duplicate"] == duplicates_before:
                return False
        if not all(p.id in temporary._paths for p in paths):
            raise ValidationError("atomic solution admission lost a protected candidate")
        self._paths, self._scores = temporary._paths, temporary._scores
        self._protected, self.counts = temporary._protected, temporary.counts
        return True

    def report(self):
        return dict(self.counts) | {"active": self.active, "protected": len(self._protected)}
