# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**TCM-KG** is a Traditional Chinese Medicine (TCM) Knowledge Graph application. It provides an AI-powered chat interface for querying TCM concepts, backed by a Neo4j knowledge graph and a MySQL conversation store. The AI uses DeepSeek (OpenAI-compatible API) for LLM responses and local SentenceTransformer embeddings for vector search.

## Running the Full Stack

```bash
# Start all services (Neo4j, MySQL, graph, chat, cloudflared, data-loader)
sudo docker compose up
```

The `data-loader` service automatically imports TCM knowledge graph dumps from `load_tcm/dump/` into Neo4j on first run (skips if data already exists).

### Docker Iteration Loop (IMPORTANT)

The service Dockerfiles bake `backend/shared/` and `backend/services/<svc>/src/` into the image via `COPY` at build time. **Editing those files on the host and running `docker compose restart` will NOT pick up the change** — the image is immutable, and `restart` only re-runs the same CMD against the existing image layers.

To apply a source change pick one of:

1. **Rebuild the image** (always works, slowest):
   ```bash
   docker compose up -d --build chat-service graph-service
   ```

2. **`docker compose watch`** (fastest dev loop, but with caveats):
   - Requires the target container to be **running** — a crashed/Exited container cannot be sync'd into; rebuild first to recover.
   - Current `develop.watch` rules use `action: sync`, which only copies files into the container; the running Python process will not re-import them. For shared-library edits to take effect, change the rule to `action: sync+restart` (see `docker-compose.yml`).
   - `docker compose watch` does NOT start services. Use `docker compose up --watch` to start + watch in one shot. `docker compose --watch` is not a valid top-level invocation — `--watch` is an `up` subcommand flag.

3. **Bind-mount override for development** (no rebuild, no watch needed):
   Add `docker-compose.override.yml` with `volumes: - ./backend/shared/src:/app/shared/src` (and the same for service `src/`); then plain `docker compose restart` is enough because the host directory shadows the image's baked-in copy.

See `mistakes.md` → `[DOCKER-01]` for the full incident and decision tree.

## Worktree Data Setup (IMPORTANT)

Large data folders live only in the **main checkout** at `/home/anton/tcm_kg/web/` and are not carried into git worktrees. Before running/testing the stack from a worktree, symlink them in:

```bash
# Run from the worktree root
ln -s /home/anton/tcm_kg/web/load_tcm/dump load_tcm/dump
ln -s /home/anton/tcm_kg/web/backend/services/chat/data backend/services/chat/data
```

Paths and rationale:
- `load_tcm/dump/` (~1.5 GB) — Neo4j JSON dumps consumed by the `data-loader` service.
- `backend/services/chat/data/` (~19 MB) — RAG markdown chapters (`test_data/`) + FAISS index (`faiss_storage/`).

Why symlinks, not copies: avoid duplicating gigabytes per worktree, keep data in sync with the main checkout, and Docker bind-mounts follow symlinks on Linux without issue. These symlinks are local-only and should not be committed.

`.env` and `.cloudflared/` may also need to be copied or symlinked from the main checkout if missing.

## Required Environment Variables

Create a `.env` file in the root:
```
DEEPSEEK_API_KEY=<your deepseek key>
FLASK_SECRET_KEY=<random secret>
```

Optionally add `.cloudflared/` with a Cloudflare tunnel credential and `config.yml` for public HTTPS access.

## Backend Development

The backend uses **uv** as the package manager with a workspace layout under `backend/`.

> ⚠️ **Always run backend commands from `backend/`**, never from inside
> `backend/services/<service>/`. Relative paths in `shared/config.py`
> (RAG index/data dirs) are resolved against the current working
> directory, so launching from a service subfolder will break RAG with
> `data_dir does not exist: services/chat/data/test_data`.

```bash
# Install all dependencies
cd backend && uv sync

# Run chat (port 5001) directly
cd backend && uv run chat-service

# Run graph (port 5000) directly
cd backend && uv run graph-service

# Run a specific package's script
cd backend && uv run --package chat chat-service
cd backend && uv run --package graph graph-service

# Add a dependency to a specific service
cd backend && uv add <package> --package chat
```

The Dockerfiles for each service live in `backend/services/<service>/Dockerfile` and build from the `backend/` context.

## Frontend Development

The frontend is a React + Vite SPA in `frontend/`.

```bash
cd frontend
npm install
npm run dev      # Vite dev server on port 5173 (proxies /api/* to port 5001)
npm run build    # Production build
npm run lint     # ESLint
```

In dev mode, auth/chat API calls go through Vite's proxy to port 5001. Graph API calls go directly to `http://127.0.0.1:5000` (bypassing the proxy).

## Architecture

### Services

| Service | Port | Purpose |
|---------|------|---------|
| `chat` | 5001 | User auth (Flask-Login + MySQL), chat/conversations, RAG pipeline, streaming AI responses |
| `graph` | 5000 | Neo4j graph queries, vector search, triplet extraction; internal-only endpoint `/api/internal/graph_data` |
| Neo4j | 7474/7687 | Knowledge graph database (TCM concepts + relationships) |
| MySQL | 3306 | User accounts, conversations, messages (`tcm_chat_db`) |

### Backend Package Structure

```
backend/
├── pyproject.toml          # uv workspace root (members: shared, services/*)
├── shared/                 # Shared library installed as a workspace package
│   └── src/shared/
│       ├── config.py       # FLASK_ENV, DEBUG_MODE, API keys
│       ├── aton.py         # debug_print(), Result_T (Rust-style error type)
│       └── tools.py
└── services/
    ├── chat/               # Main user-facing API
    │   └── src/chat/
    │       ├── main.py     # Flask app, DB models, auth routes, chat endpoints
    │       ├── deep_thinking.py  # DeepSeek LLM orchestration + hybrid RAG
    │       ├── retriever.py      # TraditionalRAG: LlamaIndex + FAISS + local embeddings
    │       ├── analyzer.py       # ChineseKnowledgeGraphAnalyzer
    │       └── scope_validator.py # TCM keyword-based scope check + LLM fallback
    └── graph/              # Graph data API
        └── src/graph/
            ├── main.py     # Flask app, Neo4j queries, triplet extraction
            └── vector_search.py  # SentenceTransformer-based Neo4j vector index search
```

### How a Chat Query Flows

1. Frontend sends user message → `chat` `/api/chat` or similar endpoint
2. `scope_validator.py` checks if query is TCM-related (keyword match, then LLM fallback)
3. `deep_thinking.py` extracts TCM concepts from the query via LLM
4. `deep_thinking.py` calls `graph` at `/api/internal/graph_data` to retrieve knowledge graph triplets
5. `retriever.py` (TraditionalRAG via LlamaIndex + FAISS) retrieves relevant text chunks from book data in `services/chat/data/`
6. Combined context (graph triplets + RAG chunks) is sent to DeepSeek for response generation
7. Response streams back to frontend

### Graph Query Priority (graph)

When searching for concepts, the graph service uses a cascade:
1. Exact CONTAINS match (outgoing then incoming relationships)
2. Case-insensitive regex match if exact yields nothing
3. Vector similarity fallback using `vector_index_384` (384-dim SentenceTransformer embeddings)

### Frontend Structure

```
frontend/src/
├── App.jsx                 # Router setup
├── pages/                  # Route-level components (Chat, Graph, GraphDetail, SignIn, Register…)
├── components/             # Shared UI (Navbar, SubpageLayout, BotanicalCanvas)
├── context/                # AuthContext, ThemeContext
└── utils/
    ├── api.js              # API_5001 / API_5000 base URL helpers; authFetch / graphFetch
    └── textFormat.js
```

### Shared Library Patterns

- `aton.debug_print(var)` — debug logging that respects `PODEBUG` flag; prints type, variable name, and location
- `aton.Result_T` — Rust-style result type with `.ok()`, `.error()`, `.unwrap()`, `.unwrap_or()`, `.and_then()`
- `shared.config` — central config (set `FLASK_ENV = 'development'` or `'production'` here)

## Data Loading

TCM knowledge graph dumps (JSON) go in `load_tcm/dump/`. The `data-loader` Docker service runs `load_tcm/load_tcm.py` on startup, which uses `loader3.py` (`ChineseKnowledgeGraphLoader`) to import them into Neo4j.

Book metadata for source citations is stored in `backend/services/graph/src/graph/book_meta.json`.

RAG document data (markdown chapters) lives in `backend/services/chat/data/test_data/`.
