"""Deadline-controlled JSON exchange with SDK-owned native executables."""

from __future__ import annotations

import json
import subprocess

from .errors import ValidationError


def json_request(executable, payload, budget):
    wire = json.dumps(payload, allow_nan=False)
    budget.check()
    process = subprocess.Popen(
        [str(executable)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        supplied = False
        while True:
            budget.check()
            try:
                stdout, stderr = process.communicate(
                    wire if not supplied else None, timeout=min(0.02, budget.remaining)
                )
                break
            except subprocess.TimeoutExpired:
                supplied = True
        if process.returncode != 0:
            raise ValidationError("native optimizer failed: " + stderr[:2000])
        try:
            result = json.loads(stdout)
        except ValueError as exc:
            raise ValidationError("native optimizer returned invalid JSON") from exc
        if not isinstance(result, dict):
            raise ValidationError("native optimizer response must be an object")
        budget.check()
        return result
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=0.1)
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream:
                stream.close()
