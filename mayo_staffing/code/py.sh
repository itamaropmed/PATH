#!/usr/bin/env bash
# Run a Python module or script inside the production image with the study folder mounted at /study.
#   code/py.sh tools/prod_run.py --input data/raw/ukg_poc_input_24w.json --out runs/prod/t30-s0 --time 30
set -euo pipefail
STUDY="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="${IMAGE:-mayo-staffing-algo:2591c0c}"
LICENSE="${HEXALY_LICENSE_FILE:-$HOME/.hexaly/license.dat}"
CPUS="${CPUS:-16}"
exec docker run --rm --user "$(id -u):$(id -g)" --cpus "$CPUS" \
  -v "$LICENSE:/opt/hexaly_15_0/license.dat:ro" \
  -v "$STUDY:/study" -w /study \
  -e HEXALY_PERMIT_DIRECTORY=/tmp/hexaly_permits -e HEXALY_CONCURRENT_USES="${HEXALY_USES:-8}" -e HEXALY_PERMIT_WAIT_SECONDS=3600 \
  "$IMAGE" sh -c 'umask 077 && exec python "$@"' sh "$@"
