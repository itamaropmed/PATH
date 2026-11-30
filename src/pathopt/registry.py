from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from .errors import ConfigurationError


@dataclass(frozen=True)
class _AdapterFactory:
    build: Any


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

    def replace(self, kind: str, name: str, plugin: Any):
        """Replace an existing binding, retaining its declared version (e.g. on a run snapshot)."""
        if name not in self._plugins.get(kind, {}):
            raise ConfigurationError(f"unknown {kind} plugin {name!r}")
        self._plugins[kind][name] = plugin
        return self

    def register_adapter_factory(self, name: str, factory, *, version: str = "1"):
        """Register a zero-argument factory returning a fresh adapter for every solve.

        Use this for adapters owning locks, solver handles, caches or budget bindings.
        Factories must not return a shared singleton.
        """
        if not callable(factory):
            raise ConfigurationError("adapter factory must be callable")
        return self.register("adapter", name, _AdapterFactory(factory), version=version)

    def adapter_for_run(self, name: str):
        """Create run-owned adapter state without copying the application's registry."""
        registered = self._plugins.get("adapter", {}).get(name)
        if isinstance(registered, _AdapterFactory):
            return self.get("adapter", name)
        adapter = self.get("adapter", name)
        clone = getattr(adapter, "clone_for_run", None)
        try:
            owned = clone() if callable(clone) else deepcopy(adapter)
        except Exception as exc:
            raise ConfigurationError(
                f"adapter {name!r} cannot be isolated; register_adapter_factory or clone_for_run is required"
            ) from exc
        if owned is adapter:
            raise ConfigurationError(f"adapter {name!r} clone must return a distinct instance")
        return owned

    def fork(self) -> Registry:
        """Copy registrations for a run; registered factories/objects retain their identities."""
        result = Registry()
        result._plugins = {kind: plugins.copy() for kind, plugins in self._plugins.items()}
        result._versions = self._versions.copy()
        return result

    def get(self, kind: str, name: str):
        try:
            plugin = self._plugins[kind][name]
        except KeyError as e:
            raise ConfigurationError(f"unknown {kind} plugin {name!r}") from e

        if isinstance(plugin, _AdapterFactory):
            adapter = plugin.build()
            required = ("validate_problem", "validate_candidate", "validate_solution", "reconstruct")
            if not all(callable(getattr(adapter, method, None)) for method in required):
                raise ConfigurationError(f"adapter factory {name!r} returned an invalid adapter")
            return adapter
        return plugin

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
