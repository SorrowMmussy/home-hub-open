# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.13.9 AS uv

# Web UI: built once here; only web/dist reaches the runtime image (no Node, no node_modules).
FROM node:24.12-bookworm-slim AS web
RUN npm install --global --no-fund --no-audit pnpm@12.15.0
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
COPY web/sdk/package.json ./sdk/
RUN pnpm install --frozen-lockfile
COPY web ./
# Feature UIs (features/<name>/ui/index.tsx) are compiled in only when listed here.
ARG HUB_FEATURES=""
COPY features /src/features
RUN HUB_FEATURES="$HUB_FEATURES" pnpm build

FROM python:3.12.16-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable
# Feature modules: each is a folder under features/. Pick them at build time,
# e.g. docker compose build --build-arg HUB_FEATURES="hub-tasks hub-morning". Empty means core only.
ARG HUB_FEATURES=""
COPY features ./features
RUN for f in $HUB_FEATURES; do \
      uv pip install --python /app/.venv/bin/python --no-cache "./features/$f" ; \
    done

FROM python:3.12.16-slim-bookworm
RUN useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin hub \
    && mkdir /data && chown hub:hub /data
COPY --from=build /app/.venv /app/.venv
COPY --from=web /src/web/dist /app/web
ENV PATH="/app/.venv/bin:$PATH" \
    HUB_WEB_DIST=/app/web \
    PYTHONUNBUFFERED=1 \
    HUB_HOST=0.0.0.0 \
    HUB_PORT=8100 \
    HUB_DATABASE_URL=sqlite:////data/hub.db
USER hub
VOLUME /data
EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8100/api/health', timeout=4)"]
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["serve"]
