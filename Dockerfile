FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db AS build

ENV UV_NO_CACHE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN python -m pip install --no-cache-dir uv==0.13.12

COPY pyproject.toml uv.lock .python-version README.md ./
COPY src/ ./src/
COPY benchmarks/ ./benchmarks/

RUN uv sync --locked --no-default-groups --group build --no-install-project \
    && uv build --no-build-isolation --python /app/.venv/bin/python --wheel --out-dir /tmp/wheels \
    && uv sync --locked --no-default-groups --no-install-project \
    && uv pip install --python /app/.venv/bin/python --no-deps /tmp/wheels/voiceguard-*.whl

FROM node:22.22.2-alpine@sha256:8ea2348b068a9544dae7317b4f3aafcdc032df1647bb7d768a05a5cad1a7683f AS frontend-build

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY frontend/ ./
RUN npm run build

FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db AS runtime

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN groupadd --system --gid 10001 voiceguard \
    && useradd --system --uid 10001 --gid voiceguard --home-dir /home/voiceguard \
        --create-home voiceguard \
    && install -d --owner=voiceguard --group=voiceguard /app/data/generated

COPY --from=build --chown=10001:10001 /app/.venv /app/.venv
COPY --from=frontend-build --chown=10001:10001 /frontend/dist /app/frontend/dist
COPY --chown=10001:10001 data/sample/phase5_calls.jsonl /app/data/sample/phase5_calls.jsonl
COPY --chown=10001:10001 data/policies/demo-v1.1.0.json /app/data/policies/demo-v1.1.0.json

USER 10001:10001

CMD ["voiceguard", "batch-audit", "--input", "/app/data/sample/phase5_calls.jsonl", "--policy", "/app/data/policies/demo-v1.1.0.json", "--database", "/app/data/generated/voiceguard.sqlite3", "--output", "/app/data/generated/phase11_audit_report.json"]
