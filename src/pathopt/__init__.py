"""PATH: user-defined objectives, pluggable path search, constrained bank recombination."""

from ._version import __version__ as __version__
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
    SolutionProposal,
    SolveConfig,
    SolveResult,
    Status,
)
from .registry import Registry, default_registry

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
    "SolutionProposal",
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

from .extensions import AdapterFunctions, register_generator_function
from .onboarding import DataContract, DecompositionSpec, FieldMap, MappingResult, Reference, TableMap
from .workflows import explore, run_for, suggest_generators

__all__ += [
    "AdapterFunctions",
    "register_generator_function",
    "DataContract",
    "DecompositionSpec",
    "FieldMap",
    "MappingResult",
    "Reference",
    "TableMap",
    "explore",
    "run_for",
    "suggest_generators",
]

from .project import Activity, ProjectModel
from .parallel import ParallelGenerator

__all__ += ["Activity", "ProjectModel", "ParallelGenerator"]

from .modeling import Model, ModelResult, Expression, Interval

__all__ += ["Model", "ModelResult", "Expression", "Interval"]

from .hypergraph import CandidateHypergraph, Hyperedge, SymbolicRelation, GraphDelta

__all__ += ["CandidateHypergraph", "Hyperedge", "SymbolicRelation", "GraphDelta"]

from .packing import PackingModel

__all__ += ["PackingModel"]
