from importlib.resources import files
import json

from .builders import BUILDERS, build


def catalog():
    return json.loads(files(__package__).joinpath("catalog.json").read_text())


def template_info(name):
    from ..errors import ConfigurationError

    result = next((x for x in catalog()["templates"] if x["id"] == name), None)
    if result is None:
        raise ConfigurationError("unknown catalogue template " + name)
    return result


__all__ = ["build", "BUILDERS", "catalog", "template_info"]


class TemplateRegistry:
    """Application-owned template pack; custom families do not require edits to built-ins."""

    def __init__(self, include_builtins=True):
        self._builders = (
            {name: ("1", lambda data, name=name: build(name, data)) for name in BUILDERS}
            if include_builtins
            else {}
        )

    def register(self, name, builder, *, version="1"):
        from ..errors import ConfigurationError

        if name in self._builders:
            raise ConfigurationError("template already registered: " + name)
        self._builders[name] = (version, builder)
        return self

    def build(self, name, data, *, version="1"):
        from ..errors import ConfigurationError
        from ..models import ProblemSpec

        if name not in self._builders or self._builders[name][0] != version:
            raise ConfigurationError("unknown template or incompatible version: " + name)
        result = self._builders[name][1](data)
        return ProblemSpec.model_validate(result.model_dump(mode="json"))

    def names(self):
        return tuple(sorted(self._builders))


__all__ += ["TemplateRegistry"]
