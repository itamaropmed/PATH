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
    "ConstraintSpec",
    "KPISpec",
    "ObjectivePhase",
    "ObjectiveSpec",
    "Optimizer",
    "PathBank",
    "PathCandidate",
    "PluginSpec",
    "ProblemSpec",
    "Registry",
    "SelectionResult",
    "SolutionProposal",
    "SolveConfig",
    "SolveResult",
    "Status",
    "default_registry",
    "solve",
]

from .calibration import CalibrationConfig, CalibrationProfile, CalibrationResult, calibrate

__all__ += ["CalibrationConfig", "CalibrationProfile", "CalibrationResult", "calibrate"]

from .migrations import Migrations
from .protocols import (
    BankSelector,
    CheckpointCodec,
    ConstraintPlugin,
    KPIPlugin,
    IncumbentFeedback,
    PathGenerator,
    ProblemAdapter,
    SearchContext,
)

__all__ += [
    "BankSelector",
    "CheckpointCodec",
    "ConstraintPlugin",
    "KPIPlugin",
    "IncumbentFeedback",
    "Migrations",
    "PathGenerator",
    "ProblemAdapter",
    "SearchContext",
]

from .extensions import AdapterFunctions, register_generator_function
from .onboarding import DataContract, DecompositionSpec, FieldMap, MappingResult, Reference, TableMap
from .workflows import explore, run_for, suggest_generators

__all__ += [
    "AdapterFunctions",
    "DataContract",
    "DecompositionSpec",
    "FieldMap",
    "MappingResult",
    "Reference",
    "TableMap",
    "explore",
    "register_generator_function",
    "run_for",
    "suggest_generators",
]

from .parallel import ParallelGenerator
from .project import Activity, ProjectModel, read_patterson

__all__ += ["Activity", "ParallelGenerator", "ProjectModel", "read_patterson"]

from .modeling import Expression, Interval, Model, ModelResult

__all__ += ["Expression", "Interval", "Model", "ModelResult"]

from .hypergraph import CandidateHypergraph, GraphDelta, Hyperedge, SymbolicRelation

__all__ += ["CandidateHypergraph", "GraphDelta", "Hyperedge", "SymbolicRelation"]

from .packing import PackingModel

__all__ += ["PackingModel"]

from .mode_schedule import ExecutionMode, ModeScheduleModel, ModeTask

__all__ += ["ExecutionMode", "ModeScheduleModel", "ModeTask"]

from .schedule_templates import load_schedule

__all__ += ["load_schedule"]

from .maxcut import MaxCutModel, read_maxcut

__all__ += ["MaxCutModel", "read_maxcut"]

from .knapsack import KnapsackModel, read_knapsack

__all__ += ["KnapsackModel", "read_knapsack"]

from .packing_templates import PackingInstance, read_conflict_packing, read_colored_packing

__all__ += ["PackingInstance", "read_conflict_packing", "read_colored_packing"]

from .discrete_templates import (
    FacilityLocation,
    CapacitatedFacilityLocation,
    QuadraticAssignment,
    CarSequencing,
    AssemblyLineBalancing,
    SteelSlab,
    SocialGolfer,
    read_discrete,
)

__all__ += [
    "FacilityLocation",
    "CapacitatedFacilityLocation",
    "QuadraticAssignment",
    "CarSequencing",
    "AssemblyLineBalancing",
    "SteelSlab",
    "SocialGolfer",
    "read_discrete",
]
