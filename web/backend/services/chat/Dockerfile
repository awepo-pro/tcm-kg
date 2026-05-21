# syntax=docker/dockerfile:1.6
# ── Stage 1: Build the React/Vite frontend ──────────────────────────────────
FROM node:20-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build
# Output: /frontend/dist/

# ── Stage 2: Python backend ──────────────────────────────────────────────────
FROM ghcr.io/astral-sh/uv:python3.10-bookworm-slim

WORKDIR /app

ENV UV_COMPILE_BYTECODE=0
ENV UV_LINK_MODE=copy
ENV UV_PROJECT_ENVIRONMENT=/app/.venv
ENV UV_HTTP_TIMEOUT=300
ENV PYTHONUNBUFFERED=1

# Git + SSH client are required to resolve the private `podbug` dependency
# declared in shared/pyproject.toml as `git = "ssh://git@github.com/..."`.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p -m 0700 /root/.ssh \
    && ssh-keyscan github.com >> /root/.ssh/known_hosts 2>/dev/null

# 1. Copy RAG data
COPY backend/services/chat/data ./services/chat/data

# 2. Copy the ROOT workspace files (pyproject.toml + lockfile)
COPY backend/pyproject.toml backend/uv.lock ./

# 3. Copy the shared library
COPY backend/shared ./shared

# 4. Copy this service's pyproject.toml
COPY backend/services/chat/pyproject.toml ./services/chat/

# 5. Install dependencies only (cached layer - no source needed yet)
#    --mount=type=ssh forwards the host SSH agent so the private podbug repo can be cloned.
RUN --mount=type=ssh --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package chat --no-install-project

# 6. Copy application source
COPY backend/services/chat/src ./services/chat/src

# Install the project itself (deps already cached above)
RUN --mount=type=ssh --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package chat

# 7. Copy the built frontend where Flask expects it
#    main.py: webpages_dir = os.path.join(current_dir, 'frontend')
#    current_dir = /app/services/chat/src/chat/
COPY --from=frontend-builder /frontend/dist ./services/chat/src/chat/frontend

ENV PATH="/app/.venv/bin:$PATH"

WORKDIR /app/services/chat

# 1 worker is mandatory: the in-memory _tasks registry is process-local.
# 16 gthread threads handle long-lived SSE streams and concurrent POSTs.
CMD ["uv", "run", "gunicorn", \
     "--bind", "0.0.0.0:5001", \
     "--worker-class", "gthread", \
     "--workers", "1", \
     "--threads", "16", \
     "--timeout", "120", \
     "--graceful-timeout", "30", \
     "--keep-alive", "5", \
     "chat.main:app"]
