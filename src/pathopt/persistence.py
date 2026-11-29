from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .errors import CheckpointError
from .models import PathCandidate, canonical


class JSONCodec:
    version = "json-1"

    def encode(self, value):
        return json.loads(canonical(value))

    def decode(self, value):
        return value


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream, sort_keys=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_checkpoint(path, problem, config, bank, incumbent, generators, rng, codec=None):
    codec = codec or JSONCodec()
    states = []
    for generator in generators:
        dump = getattr(generator, "checkpoint_state", None)
        if dump is None and not getattr(generator, "stateless", False):
            raise CheckpointError(
                "stateful generator needs checkpoint_state/restore_state or a stateless declaration"
            )
        states.append(dump() if dump else None)
    atomic_json(
        path,
        {
            "version": "1.0",
            "codec": codec.version,
            "problem_fingerprint": problem.fingerprint,
            "semantics": problem.semantics,
            "search": [s.model_dump(mode="json") for s in config.generators],
            "selector": config.selector.model_dump(mode="json"),
            "scheduler": config.scheduler,
            "master_workers": config.master_workers,
            "candidates": [p.model_dump(mode="json") for p in bank.candidates],
            "incumbent": [p.model_dump(mode="json") for p in incumbent],
            "rng": rng.getstate(),
            "states": codec.encode(states),
            "counts": bank.report(),
        },
    )


def load_checkpoint(path, codec=None):
    codec = codec or JSONCodec()
    try:
        value = json.loads(Path(path).read_text())
        if value["version"] != "1.0" or value["codec"] != codec.version:
            raise CheckpointError("unsupported checkpoint version or codec")
        value["candidates"] = [PathCandidate.model_validate(p) for p in value["candidates"]]
        value["incumbent"] = [PathCandidate.model_validate(p) for p in value["incumbent"]]
        value["states"] = codec.decode(value["states"])
        return value
    except (KeyError, ValueError, OSError) as e:
        raise CheckpointError(f"invalid checkpoint: {e}") from e


def tuples(value):
    return tuple(tuples(v) for v in value) if isinstance(value, list) else value
