#!/usr/bin/env bash
# Run a Python script inside the production image with the study folder mounted at /study.
# Usage: docker/pyrun.sh [--cpus N] path/script.py [args...]
set -euo pipefail
cd "$(dirname "$0")/.."
cpus=16
if [ "${1:-}" = "--cpus" ]; then cpus=$2; shift 2; fi
exec docker run --rm --user "$(id -u):$(id -g)" --cpus "$cpus" --tmpfs /tmp/prometheus_multiproc:mode=1777 \
  -e PYTHONPATH=/app:/study -e SOLVER_CPU_BUDGET="$cpus" -e MAX_REHAB_SOLVER_TIME=100000 \
  -v "$PWD:/study" -w /study reuth-algo:83f41f9 python -u "$@"
