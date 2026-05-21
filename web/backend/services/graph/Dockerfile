# Use the official uv image
FROM ghcr.io/astral-sh/uv:python3.10-bookworm-slim

# Set the working directory
WORKDIR /app

# Enable bytecode compilation and set link mode
ENV UV_COMPILE_BYTECODE=0
ENV UV_LINK_MODE=copy
ENV UV_PROJECT_ENVIRONMENT=/app/.venv
ENV UV_HTTP_TIMEOUT=300
ENV PYTHONUNBUFFERED=1

# 1. Copy the ROOT workspace files first, only need this uv.lock
COPY pyproject.toml uv.lock ./

# 2. Copy the shared library
COPY shared ./shared

# 3. Copy the specific service's pyproject.toml
# We put it in the exact same relative path as your local machine
COPY services/graph/pyproject.toml ./services/graph/

# 4. Install dependencies only (cached layer - no source needed yet)
RUN --mount=type=cache,target=/root/.cache/uv,sharing=locked \
    uv sync --frozen --no-dev --package graph --no-install-project

# 5. Copy the application source
COPY services/graph/src ./services/graph/src

# 6. Install the project itself (deps already cached above)
RUN --mount=type=cache,target=/root/.cache/uv,sharing=locked \
    uv sync --frozen --no-dev --package graph

# Ensure the virtual environment is on PATH
ENV PATH="/app/.venv/bin:$PATH"

# Set workdir to the service folder for execution
WORKDIR /app/services/graph

CMD ["uv", "run", "graph-service"]
