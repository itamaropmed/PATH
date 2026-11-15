# syntax=docker/dockerfile:1.27
# Mirror of svc-algo-optimizations/Dockerfile (main 83f41f9), built from ~/studies/reuth as context.
# Only the dependency step differs: public packages are the exact uv.lock pins
# (docker/requirements-public.txt, from `uv export --frozen --no-dev`), and the four Opmed packages
# are installed from their GitHub sources at the tags the lock pins, instead of CodeArtifact.
FROM python:3.14-trixie AS base

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV UV_COMPILE_BYTECODE=1
ENV UV_COMPILE_BYTECODE_TIMEOUT=300
ENV UV_LINK_MODE=copy
ENV UV_PYTHON_DOWNLOADS=never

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

RUN mkdir -p /etc/ssl/docdb /opt/hexaly_15_0 /tmp/prometheus_multiproc && \
    python -c "from urllib.request import urlretrieve; urlretrieve('https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem', '/etc/ssl/docdb/global-bundle.pem')"

ARG HEXALY_LICENSE_KEY
RUN case "${HEXALY_LICENSE_KEY}" in \
        "LICENSE_KEY = "*) printf '%s\n' "${HEXALY_LICENSE_KEY}" ;; \
        *) printf 'LICENSE_KEY = %s\n' "${HEXALY_LICENSE_KEY}" ;; \
    esac > /opt/hexaly_15_0/license.dat

FROM python:3.14-slim-trixie AS python_runtime

RUN rm -rf /usr/local/bin/pip* /usr/local/lib/python*/ensurepip /usr/local/lib/python*/site-packages/pip*

FROM gcr.io/distroless/base-debian13:nonroot AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=python_runtime /usr/local /usr/local
COPY --from=python_runtime /usr/lib /usr/lib
COPY --from=base /etc/ssl/docdb/global-bundle.pem /etc/ssl/docdb/global-bundle.pem
COPY --from=base --chown=nonroot:nonroot /opt/hexaly_15_0/license.dat /opt/hexaly_15_0/license.dat
COPY --from=base --chown=nonroot:nonroot /tmp/prometheus_multiproc /tmp/prometheus_multiproc
COPY --link --from=base /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"

WORKDIR /app
ENV PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus_multiproc

COPY --link code/svc-algo-optimizations/init.py code/svc-algo-optimizations/metrics.py code/svc-algo-optimizations/queue_listener.py code/svc-algo-optimizations/const_paths.py code/svc-algo-optimizations/start_api.py ./
COPY --link code/svc-algo-optimizations/bi_observability ./bi_observability
COPY --link code/svc-algo-optimizations/alternative_plans ./alternative_plans
COPY --link code/svc-algo-optimizations/block_allocation ./block_allocation
COPY --link code/svc-algo-optimizations/case_optimization ./case_optimization
COPY --link code/svc-algo-optimizations/dev_solve ./dev_solve
COPY --link code/svc-algo-optimizations/hexaly_common ./hexaly_common
COPY --link --exclude=scripts/run_threebirds_cpsat_experiment.py code/svc-algo-optimizations/rehabilitation_allocation ./rehabilitation_allocation
COPY --link code/svc-algo-optimizations/staff_optimization ./staff_optimization
COPY --link code/svc-algo-optimizations/staff_rostering_optimization ./staff_rostering_optimization
COPY --link code/svc-algo-optimizations/shared ./shared
COPY --link code/svc-algo-optimizations/utils ./utils
COPY --link code/svc-algo-optimizations/otel ./otel

FROM runtime AS production
