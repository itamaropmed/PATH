"""PATH: user-defined objectives, pluggable path search, constrained bank recombination."""

from .bank import PathBank
from .engine import Optimizer, solve
from .models import (
    ConstraintSpec,
    KPISpec,
    ObjectivePhase,
    ObjectiveSpec,
    PathCandidate,
    PluginSpec,
    ProblemSpec,
    SelectionResult,
    SolveConfig,
    SolveResult,
    Status,
)
from .registry import Registry, default_registry

__version__ = "0.1.0"
__all__ = [
    "Optimizer",
    "solve",
    "ProblemSpec",
    "ObjectiveSpec",
    "ObjectivePhase",
    "KPISpec",
    "ConstraintSpec",
    "PathCandidate",
    "PathBank",
    "SolveConfig",
    "SolveResult",
    "PluginSpec",
    "SelectionResult",
    "Status",
    "Registry",
    "default_registry",
]

from .calibration import CalibrationConfig, CalibrationProfile, CalibrationResult, calibrate

__all__ += ["CalibrationConfig", "CalibrationProfile", "CalibrationResult", "calibrate"]

from .protocols import (
    BankSelector,
    CheckpointCodec,
    ConstraintPlugin,
    KPIPlugin,
    PathGenerator,
    ProblemAdapter,
    SearchContext,
)
from .migrations import Migrations

__all__ += [
    "ProblemAdapter",
    "PathGenerator",
    "BankSelector",
    "KPIPlugin",
    "ConstraintPlugin",
    "CheckpointCodec",
    "SearchContext",
    "Migrations",
]
