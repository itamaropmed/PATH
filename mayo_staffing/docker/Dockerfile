# syntax=docker/dockerfile:1.27
# Mirror of svc-algo-optimizations/Dockerfile (main 2591c0c), built from ~/studies/mayo_staffing as context.
# Public packages are the exact uv.lock pins (docker/requirements-public.txt, from `uv export --frozen --no-dev`);
# the four Opmed packages are installed from their GitHub sources at the tags the lock pins.
# The Hexaly license is not baked in: mount it at /opt/hexaly_15_0/license.dat when running (see code/py.sh).
FROM python:3.14-trixie AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_COMPILE_BYTECODE_TIMEOUT=300 \
    UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
WORKDIR /app
SHELL ["/bin/bash", "-c"]

COPY code/pkgs /tmp/pkgs
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=docker/requirements-public.txt,target=/tmp/requirements-public.txt \
    uv venv --python /usr/local/bin/python3.14 /app/.venv && \
    uv pip install --python /app/.venv/bin/python -r /tmp/requirements-public.txt && \
    uv pip install --python /app/.venv/bin/python --no-deps \
        /tmp/pkgs/pkg-logging-utils /tmp/pkgs/pkg-models /tmp/pkgs/pkg-service-utils /tmp/pkgs/pkg-opmed-utils
RUN mkdir -p /opt/hexaly_15_0 /tmp/prometheus_multiproc

FROM python:3.14-slim-trixie AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus_multiproc \
    PATH="/app/.venv/bin:$PATH" ALGO_ROOT=/app
COPY --from=base /app/.venv /app/.venv
COPY --from=base /opt/hexaly_15_0 /opt/hexaly_15_0
COPY --from=base /tmp/prometheus_multiproc /tmp/prometheus_multiproc
WORKDIR /app
COPY code/svc-algo-optimizations/init.py code/svc-algo-optimizations/metrics.py code/svc-algo-optimizations/const_paths.py ./
COPY code/svc-algo-optimizations/hexaly_common ./hexaly_common
COPY code/svc-algo-optimizations/staff_rostering_optimization ./staff_rostering_optimization
COPY code/svc-algo-optimizations/staff_optimization ./staff_optimization
COPY code/svc-algo-optimizations/shared ./shared
COPY code/svc-algo-optimizations/utils ./utils
COPY code/svc-algo-optimizations/otel ./otel
COPY code/svc-algo-optimizations/bi_observability ./bi_observability
RUN chmod -R a+rX /app /opt/hexaly_15_0 /tmp/prometheus_multiproc && chmod a+w /tmp/prometheus_multiproc
