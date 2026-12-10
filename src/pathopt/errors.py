class PathOptError(Exception):
    """Base SDK error."""


class ConfigurationError(PathOptError, ValueError):
    pass


class UnsupportedFeature(ConfigurationError):
    pass


class ProfileMismatch(ConfigurationError):
    pass


class CheckpointError(ConfigurationError):
    pass


class BudgetExpired(PathOptError):
    pass


class ValidationError(PathOptError):
    pass


class WorkerTimeout(RuntimeError):
    """An isolated search slice ended without a completed result; the worker was stopped."""
