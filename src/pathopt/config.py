from pathlib import Path
import json

from .errors import ConfigurationError
from .models import ProblemSpec, SolveConfig


def load_document(path):
    path = Path(path)
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml

        value = yaml.safe_load(path.read_text())
    else:
        value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ConfigurationError("configuration must be an object")
    return value


def load_problem(path, migrations=None):
    value = load_document(path)
    if migrations is not None:
        value = migrations.migrate(value)
    return ProblemSpec.model_validate(value)


def load_config(path):
    return SolveConfig.model_validate(load_document(path))
