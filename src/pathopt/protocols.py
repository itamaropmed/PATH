from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from random import Random
from typing import Any, Protocol

from .budget import Budget
from .models import PathCandidate, ProblemSpec, SelectionResult, SolutionProposal


@dataclass(frozen=True)
class IncumbentFeedback:
    """Owned, immutable metadata emitted only after full-solution validation/admission.

    Phase values use the SDK's maximization-oriented lexicographic convention.
    Attribution from selected candidate IDs is a search heuristic, not causal proof.
    """

    elapsed_s: float
    selected_ids: tuple[str, ...]
    previous_ids: tuple[str, ...]
    phase_values: tuple[float, ...]
    previous_phase_values: tuple[float, ...]


@dataclass
class SearchContext:
    problem: ProblemSpec
    adapter: Any
    registry: Any
    rng: Random
    incumbent: tuple[PathCandidate, ...] = ()
    bank: tuple[PathCandidate, ...] = ()
    state: dict[str, Any] = field(default_factory=dict)

    def rank(self, path: PathCandidate) -> tuple[float, ...]:
        scorer = getattr(self.adapter, "candidate_score", None)
        if scorer:
            from .evaluation import normalize_rank

            return normalize_rank(scorer(self.problem, path))
        from .evaluation import evaluate

        return evaluate(self.problem, (path,), self.registry).phase_values

    def score(self, path: PathCandidate) -> float:
        """Scalar shorthand for a single phase; use rank() for lexicographic selection."""
        return self.rank(path)[-1]

    def delta(self, a: PathCandidate, b: PathCandidate) -> float:
        for x, y in zip(self.rank(a), self.rank(b)):
            if abs(x - y) > 1e-9:
                return x - y
        return 0.0

    def valid(self, path: PathCandidate) -> bool:
        from .evaluation import validate_candidate

        return not validate_candidate(self.problem, path, self.adapter, self.registry)


class ProblemAdapter(Protocol):
    version: str

    def validate_problem(self, problem: ProblemSpec) -> None: ...
    def validate_candidate(self, problem: ProblemSpec, path: PathCandidate) -> list[str]: ...
    def reconstruct(self, problem: ProblemSpec, selected: tuple[PathCandidate, ...]) -> Any: ...
    def validate_solution(
        self, problem: ProblemSpec, selected: tuple[PathCandidate, ...], budget: Budget
    ) -> list[str]: ...
    def random_candidate(self, problem: ProblemSpec, partition: str, rng: Random) -> PathCandidate: ...
    def mutate(self, problem: ProblemSpec, path: PathCandidate, rng: Random) -> PathCandidate: ...
    def crossover(
        self, problem: ProblemSpec, a: PathCandidate, b: PathCandidate, rng: Random
    ) -> PathCandidate: ...
    def repair(self, problem: ProblemSpec, path: PathCandidate, rng: Random) -> PathCandidate | None: ...


class PathGenerator(Protocol):
    def generate(
        self, context: SearchContext, budget: Budget
    ) -> Iterable[PathCandidate | SolutionProposal]: ...


class BankSelector(Protocol):
    def validate_capabilities(self, problem: ProblemSpec, registry: Any) -> None: ...
    def solve(
        self,
        context: SearchContext,
        bank: tuple[PathCandidate, ...],
        budget: Budget,
        warm_start: tuple[PathCandidate, ...] = (),
    ) -> SelectionResult: ...


class KPIPlugin(Protocol):
    def evaluate(self, problem, selected, parameters) -> float: ...
    def encode(self, compilation, parameters): ...


class ConstraintPlugin(Protocol):
    def validate_spec(self, spec) -> None: ...
    def violation(self, problem, selected, spec) -> float: ...
    def encode(self, compilation, spec): ...


class CheckpointCodec(Protocol):
    version: str

    def encode(self, state: Any) -> Any: ...
    def decode(self, data: Any) -> Any: ...
