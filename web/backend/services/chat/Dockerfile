# ── Stage 1: Build the React/Vite frontend ──────────────────────────────────
# node:20-slim ships npm 10.8.2 which has the "Exit handler never called!" bug
# that silently aborts installs (no vite in node_modules/.bin). node:22-slim
# ships npm 10.9.8, which installs correctly. Verified by reproduction.
FROM node:22-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
# --include=dev forces devDependencies (vite, eslint, etc.) regardless of any
# inherited NODE_ENV. npm cache mount speeds up rebuilds.
RUN --mount=type=cache,target=/root/.npm \
    npm ci --include=dev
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

# 1. Copy RAG data
COPY backend/services/chat/data ./services/chat/data

# 2. Copy the ROOT workspace files (pyproject.toml + lockfile)
COPY backend/pyproject.toml backend/uv.lock ./

# 3. Copy the shared library
COPY backend/shared ./shared

# 4. Copy this service's pyproject.toml
COPY backend/services/chat/pyproject.toml ./services/chat/

# 5. Install dependencies only (cached layer - no source needed yet)
RUN --mount=type=cache,target=/root/.cache/uv,sharing=locked \
    uv sync --frozen --no-dev --package chat --no-install-project

# 5b. Pre-download the SentenceTransformer embedding model into the image so
#     chat-service doesn't hit huggingface.co for file content on startup.
#     allow_patterns keeps only the safetensors + tokenizer/config files
#     SentenceTransformer actually loads, dropping ONNX/OpenVINO/TF/.bin variants
#     (image layer ~480MB instead of ~4GB).
ENV HF_HOME=/opt/hf-cache
ARG RAG_EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
RUN uv run --no-sync python -c "from huggingface_hub import snapshot_download; snapshot_download('${RAG_EMBEDDING_MODEL}', allow_patterns=['*.json', '*.txt', '*.md', 'sentencepiece.bpe.model', 'model.safetensors', '1_Pooling/*'])"

# 6. Copy application source
COPY backend/services/chat/src ./services/chat/src

# Install the project itself (deps already cached above)
RUN --mount=type=cache,target=/root/.cache/uv,sharing=locked \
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
