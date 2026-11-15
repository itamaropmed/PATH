"""Run PATH on a Dev Solve rehab request and serve production's response for its best schedule."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import boto3
from logging_utils import get_logger

from utils.cpu_budget import USABLE_CPUS

logger = get_logger()

ARTIFACTS = ('result.json', 'schedule.json', 'feasibility.json', 'progress.log')


def is_path_devrun(body: dict) -> bool:
    return 'devrun_fixture' in (body.get('trace_data') or {})


def solve_with_path(body: dict) -> str:
    trace = body.get('trace_data') or {}
    seed = secrets.randbelow(20_000)
    run_id = f'{trace.get("devrun_input_sha256", "unknown")[:12]}/seed-{seed}'
    with tempfile.TemporaryDirectory() as work:
        input_path, out_dir = Path(work, 'input.json'), Path(work, 'out')
        input_path.write_text(json.dumps(body))
        print(f'PATH start run={run_id} cores={USABLE_CPUS} seconds={body["max_solver_time"]}', flush=True)
        subprocess.run(
            [sys.executable, '-u', '-m', 'path.path_runner', str(input_path), str(out_dir),
             '--cores', str(USABLE_CPUS), '--seconds', str(body['max_solver_time']), '--seed', str(seed)],
            check=True,
        )
        _upload_artifacts(out_dir, run_id)
        feasibility = json.loads(Path(out_dir, 'feasibility.json').read_text())
        print(f'PATH done run={run_id} feasibility={json.dumps(feasibility)}', flush=True)
        return Path(out_dir, 'output.json').read_text()


def _upload_artifacts(out_dir: Path, run_id: str) -> None:
    bucket = os.environ['HISTORY_REPORT_BUCKET']
    s3 = boto3.client('s3')
    for name in (*ARTIFACTS, *sorted(p.name for p in out_dir.glob('rejected-*.pkl'))):
        if Path(out_dir, name).exists():
            s3.upload_file(str(Path(out_dir, name)), bucket, f'path_study/{run_id}/{name}')
    logger.info('PATH artifacts at s3://%s/path_study/%s/', bucket, run_id)
