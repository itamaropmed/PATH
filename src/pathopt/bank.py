from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable

from .errors import ConfigurationError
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
    def active(self) -> int:
        return len(self._paths)

    def protect(self, paths: Iterable[PathCandidate]):
        ids = {p.id for p in paths}
        if len(ids) > self.alpha:
            raise ConfigurationError("alpha is smaller than the protected incumbent")
        self._protected = ids

    def admit(self, path: PathCandidate, validate: Callable, score: Callable) -> bool:
        self.counts["generated"] += 1
        if path.partition not in self.partitions or not validate(path):
            self.counts["rejected"] += 1
            return False
        key = path.signature
        if key in self._paths:
            self.counts["duplicate"] += 1
            return False
        p = path.model_copy(deep=True)
        old = dict(self._paths)
        value = score(p)
        rank = tuple(float(v) for v in value) if isinstance(value, (tuple, list)) else (float(value),)
        self._paths[key], self._scores[key] = p, rank
        while True:
            per = Counter(v.partition for v in self._paths.values())
            excessive = {
                k for k, n in per.items() if self.per_partition_limit and n > self.per_partition_limit
            }
            if not excessive and len(self._paths) <= self.alpha:
                break
            removable = [
                k
                for k, v in self._paths.items()
                if k not in self._protected
                and per[v.partition] > 1
                and (not excessive or v.partition in excessive)
            ]
            if not removable:
                self._paths = old
                self._scores.pop(key, None)
                self.counts["rejected"] += 1
                return False
            victim = min(removable, key=lambda k: (self._scores[k], k))
            self._paths.pop(victim)
            self._scores.pop(victim)
            if victim != key:
                self.counts["evicted"] += 1
        if key not in self._paths:
            self.counts["rejected"] += 1
            return False
        self.counts["admitted"] += 1
        return True

    def report(self):
        return dict(self.counts) | {"active": self.active, "protected": len(self._protected)}
