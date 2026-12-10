"""Explicit, application-owned schema migrations; no automatic guessing of renamed fields."""

from __future__ import annotations

import copy
from collections import deque

from .errors import ConfigurationError


class Migrations:
    def __init__(self):
        self._steps = {}

    def register(self, source, target, transform):
        if source == target or (source, target) in self._steps:
            raise ConfigurationError("duplicate or identity migration")
        self._steps[(source, target)] = transform
        return self

    def migrate(self, document, target="1.0"):
        value = copy.deepcopy(document)
        source = value.get("schema_version")
        if source == target:
            return value
        queue = deque([(source, [])])
        visited = {source}
        route = None
        while queue:
            current, steps = queue.popleft()
            if current == target:
                route = steps
                break
            for (a, b), function in self._steps.items():
                if a == current and b not in visited:
                    visited.add(b)
                    queue.append((b, [*steps, (b, function)]))
        if route is None:
            raise ConfigurationError(f"no explicit migration from {source!r} to {target!r}")
        for version, function in route:
            value = function(value)
            if not isinstance(value, dict) or value.get("schema_version") != version:
                raise ConfigurationError("migration did not produce its declared schema version")
        return value
