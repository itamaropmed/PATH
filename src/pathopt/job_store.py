"""Optional single-owner SQLite journal for service metadata and validated results.

Raw instance text, authentication tokens and live process/solver handles are not stored.
This is historical job recovery, not solver checkpoint/resume or a distributed queue.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Literal

from pydantic import Field, StrictInt, model_validator

from ._version import __version__
from .models import Spec, canonical


class JobStoreError(RuntimeError):
    pass


class StoredJob(Spec):
    schema_version: Literal[1] = 1
    sdk_version: str = __version__
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    family: str
    params: dict = Field(default_factory=dict)
    seconds: float = Field(gt=0)
    workers: StrictInt = Field(ge=1)
    seed: StrictInt = Field(ge=0, lt=2**31)
    submitted: float
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    started: float | None = None
    finished: float | None = None
    trace: list[dict] = Field(default_factory=list)
    result: dict | None = None
    incumbent: dict | None = None
    error: str | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.status == "completed" and (not self.result or "objective" not in self.result):
            raise ValueError("completed stored job requires an objective field")
        if self.status in ("queued", "running") and self.result is not None:
            raise ValueError("active stored job cannot carry a final result")
        return self


class SQLiteJobStore:
    """One live manager per local database; FULL synchronous transactional snapshots."""

    application_id = 0x50415448

    def __init__(self, path):
        self.connection = None
        path = Path(path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        try:
            conn = sqlite3.connect(path, timeout=0, check_same_thread=False)
            self.connection = conn
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("PRAGMA locking_mode=EXCLUSIVE")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            app = conn.execute("PRAGMA application_id").fetchone()[0]
            tables = conn.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            if (version, app) != (1, self.application_id) and (version, app, tables) != (0, 0, []):
                raise JobStoreError("unsupported or unrelated job store schema")
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("BEGIN EXCLUSIVE")
            if version == 0:
                conn.execute(
                    "CREATE TABLE jobs (id TEXT PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)"
                )
            # A write acquires the exclusive lock for this connection's lifetime.
            conn.execute(f"PRAGMA application_id={self.application_id}")
            conn.execute("PRAGMA user_version=1")
            conn.commit()
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise JobStoreError("job store integrity check failed")
        except Exception as exc:
            self.close()
            if isinstance(exc, JobStoreError):
                raise
            raise JobStoreError("could not open job store: " + str(exc)) from exc

    def load(self):
        try:
            rows = self.connection.execute("SELECT id, payload, digest FROM jobs ORDER BY rowid").fetchall()
            results = []
            for key, payload, digest in rows:
                if hashlib.sha256(payload.encode()).hexdigest() != digest:
                    raise JobStoreError("job store snapshot checksum mismatch")
                record = StoredJob.model_validate(json.loads(payload))
                if record.id != key:
                    raise JobStoreError("job store identity mismatch")
                results.append(record)
            return results
        except JobStoreError:
            raise
        except Exception as exc:
            raise JobStoreError("invalid job store snapshot: " + str(exc)) from exc

    def save(self, job):
        try:
            fields = {name: getattr(job, name) for name in StoredJob.model_fields if hasattr(job, name)}
            if getattr(job, "recovery", None):
                fields["sdk_version"] = job.recovery["stored_sdk_version"]
            record = StoredJob.model_validate(fields)
            payload = canonical(record.model_dump(mode="json"))
            digest = hashlib.sha256(payload.encode()).hexdigest()
            with self.connection:
                self.connection.execute(
                    "INSERT INTO jobs(id,payload,digest) VALUES(?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,digest=excluded.digest",
                    (record.id, payload, digest),
                )
        except Exception as exc:
            raise JobStoreError("could not persist job snapshot: " + str(exc)) from exc

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None
