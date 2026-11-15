#!/usr/bin/env bash
# Usage: tools/run.sh CORES SEED SECONDS OUTDIR   (runs production CP-SAT on data/bl_oct19_input.json in bl-algo:dbf902e)
set -euo pipefail
cd "$(dirname "$0")/.."
C=$1; S=$2; T=$3; OUT=$4
mkdir -p "$OUT"
exec docker run --rm --name "bl-$(basename "$OUT")" --user "$(id -u):$(id -g)" --cpus "$C" --tmpfs /tmp/prometheus_multiproc:mode=1777 \
  -e PYTHONPATH=/app:/study -e LOG_LEVEL=WARNING -v "$PWD:/study" -w /study bl-algo:dbf902e \
  python -u /study/tools/prod_cpsat.py data/bl_oct19_input.json "$OUT" --cores "$C" --seed "$S" --seconds "$T"
