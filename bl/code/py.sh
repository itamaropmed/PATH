#!/usr/bin/env bash
# Run a Python module or script in the production image with ~/studies/bl mounted at /study and pathbl on the path.
# Usage: pathbl/py.sh [--cpus N] ARGS...   (e.g. pathbl/py.sh -m path.breakdown data/x.json sched.json)
set -euo pipefail
cd "$(dirname "$0")/.."
cpus=16
if [ "${1:-}" = "--cpus" ]; then cpus=$2; shift 2; fi
exec docker run --rm --user "$(id -u):$(id -g)" --cpus "$cpus" --tmpfs /tmp/prometheus_multiproc:mode=1777 \
  -e PYTHONPATH=/app:/study/pathbl -e SOLVER_CPU_BUDGET="$cpus" -e MAX_REHAB_SOLVER_TIME=100000 -e LOG_LEVEL=WARNING \
  -v "$PWD:/study" -w /study bl-algo:dbf902e python -u "$@"
