from __future__ import annotations

from ..errors import ConfigurationError
from ..models import PathCandidate


class FiniteAdapter:
    """A general finite-decision adapter: each partition has explicitly defined alternatives.

    This is also a useful contract-test adapter, not a claim that large domains should be enumerated.
    Domain implementations can replace every operator with lazy or structured search.
    """

    version = "1"

    def _index(self, problem):
        if getattr(self, "_problem_ref", None) is not problem:
            if not isinstance(problem.data.get("candidates"), list):
                raise ConfigurationError("finite adapter requires data.candidates")
            paths = tuple(PathCandidate.model_validate(v) for v in problem.data["candidates"])
            by_partition = {k: [] for k in problem.partitions}
            for path in paths:
                by_partition.setdefault(path.partition, []).append(path)
            self._problem_ref = problem
            self._paths = paths
            self._by_partition = by_partition
            self._by_id = {p.id: p for p in paths}

    def catalog(self, problem, partition=None):
        self._index(problem)
        yield from self._paths if partition is None else self._by_partition.get(partition, ())

    def validate_problem(self, problem):
        if problem.adapter_version != self.version:
            raise ConfigurationError("unsupported finite adapter version")
        if not isinstance(problem.data.get("candidates"), list):
            raise ConfigurationError("finite adapter requires data.candidates")
        if {p.partition for p in self.catalog(problem)} != set(problem.partitions):
            raise ConfigurationError("catalog must cover exactly the declared partitions")

    def validate_candidate(self, problem, path):
        # Compare the complete candidate, not just its id: reject tampered metric/resource values.
        self._index(problem)
        expected = self._by_id.get(path.id)
        if expected is None:
            return ["candidate is not in the declared finite domain"]
        actual = path.model_dump(exclude={"source", "revision"})
        return (
            []
            if actual == expected.model_dump(exclude={"source", "revision"})
            else ["candidate data mismatch"]
        )

    def reconstruct(self, problem, selected):
        return {p.partition: p.payload for p in selected}

    def validate_solution(self, problem, selected, budget):
        for p in selected:
            budget.check()
            errors = self.validate_candidate(problem, p)
            if errors:
                return errors
        return []

    def random_candidate(self, problem, partition, rng):
        return rng.choice(list(self.catalog(problem, partition)))

    def mutate(self, problem, path, rng):
        return self.random_candidate(problem, path.partition, rng)

    def crossover(self, problem, a, b, rng):
        return rng.choice((a, b))

    def repair(self, problem, path, rng):
        return None if self.validate_candidate(problem, path) else path

    def refresh_candidate(self, problem, path):
        return next((p for p in self.catalog(problem, path.partition) if p.id == path.id), None)
