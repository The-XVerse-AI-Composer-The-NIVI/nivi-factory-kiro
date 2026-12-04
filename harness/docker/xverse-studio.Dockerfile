# NIVI Factory v0.22: build/test image for an X-Verse Studio checkout (repo xverse-studio). The lock is authoritative:
# `uv sync --frozen` fetches the pinned platform SDK at image build (network); tests then run offline.
# v0.23.13: dependencies are installed in their own layer from the lock files only, BEFORE the code is copied, so a code
# change rebuilds only the code layer (seconds) instead of reinstalling ~4.4 GB of dependencies on every harness check.
FROM python:3.13-slim
ARG UV_VERSION=0.12.17
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir "uv==${UV_VERSION}"
WORKDIR /home/source/xverse-studio
COPY pyproject.toml uv.lock ./
COPY services/studio-api/pyproject.toml services/studio-api/
# v0.23.17: pytest-xdist (factory test tool only, not in Studio's lock) so the harness can run the suite on 4 workers;
# installed after the final sync (a sync removes packages that are not in the lock). Trial 2026-11-12: 2 runs on 4 workers = serial result (1595 passed, same 1
# failure), 10-13 min instead of 54 min.
RUN uv sync --frozen --no-install-workspace
COPY . .
RUN uv sync --frozen && uv pip install --python .venv/bin/python "pytest-xdist==3.6.1"
