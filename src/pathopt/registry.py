from __future__ import annotations

from typing import Any

from .errors import ConfigurationError


class Registry:
    """Open, per-application plugin registry. No algorithm whitelist or dynamic code evaluation."""

    def __init__(self):
        self._plugins: dict[str, dict[str, Any]] = {}
        self._versions: dict[tuple[str, str], str] = {}

    def register(self, kind: str, name: str, plugin: Any, *, version: str = "1"):
        if name in self._plugins.get(kind, {}):
            raise ConfigurationError(f"{kind} plugin {name!r} already registered")
        self._plugins.setdefault(kind, {})[name] = plugin
        self._versions[(kind, name)] = version
        return self

    def fork(self) -> Registry:
        """Copy registrations for a run; registered factories/objects retain their identities."""
        result = Registry()
        result._plugins = {kind: plugins.copy() for kind, plugins in self._plugins.items()}
        result._versions = self._versions.copy()
        return result

    def get(self, kind: str, name: str):
        try:
            return self._plugins[kind][name]
        except KeyError as e:
            raise ConfigurationError(f"unknown {kind} plugin {name!r}") from e

    def names(self, kind: str) -> tuple[str, ...]:
        return tuple(sorted(self._plugins.get(kind, {})))

    def require_version(self, kind, name, version):
        self.get(kind, name)
        if self._versions[(kind, name)] != version:
            raise ConfigurationError(f"{kind} plugin {name!r} version mismatch")

    def create(self, kind: str, spec):
        self.require_version(kind, spec.name, spec.version)
        factory = self.get(kind, spec.name)
        return factory(**spec.parameters)


def default_registry():
    from .adapters.blackbox import BlackBoxAdapter
    from .adapters.finite import FiniteAdapter
    from .constraints import register_constraints
    from .generators import CPSATLNSGenerator, GeneticGenerator, MILPGenerator, SimulatedAnnealingGenerator
    from .metrics import register_metrics
    from .milp import MILPSelector
    from .native import RustSelector
    from .parallel import ParallelGenerator
    from .search import PortfolioGenerator, RandomRestartGenerator, TabuGenerator
    from .selectors import CPSATSelector, EnumeratingSelector

    registry = Registry()
    registry.register("adapter", "finite", FiniteAdapter())
    registry.register("adapter", "blackbox", BlackBoxAdapter())
    for name, cls in [
        ("cpsat_lns", CPSATLNSGenerator),
        ("milp", MILPGenerator),
        ("ga", GeneticGenerator),
        ("sa", SimulatedAnnealingGenerator),
        ("random_restart", RandomRestartGenerator),
        ("tabu", TabuGenerator),
        ("portfolio", PortfolioGenerator),
        ("parallel", ParallelGenerator),
    ]:
        registry.register("generator", name, cls)
    registry.register("selector", "cpsat", CPSATSelector)
    registry.register("selector", "hypergraph", CPSATSelector)
    registry.register("selector", "enumerate", EnumeratingSelector)
    registry.register("selector", "milp", MILPSelector)
    registry.register("selector", "rust", RustSelector)
    register_constraints(registry)
    register_metrics(registry)
    return registry
