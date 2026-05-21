# Agentic Mistakes Registry (mistakes.md)

This registry caches past failures and the corresponding fixes to prevent future repetition. It serves as a RAG (Retrieval-Augmented Generation) cache for agentic self-correction.

## Mistake RAG Pattern

### [Mistake-ID] [Category] - [Short Description]
**Problem**:
- Description of what went wrong.
- **Lines of Code (Mistake)**:
```python
# Insert offending code here
```
**Impact**: Why it was wrong (e.g., memory leak, security risk).
**Fix**:
- How it was resolved.
- **Corrected Code**:
```python
# Insert fixed code here
```
**Prevention**: How to avoid this via skill/standard.

---

## 1. [DOCKER-01] Image Layer - `docker compose restart` does not pick up host source edits

**Problem**:
- After editing `backend/shared/src/shared/aton_logging.py` on the host to fix an `AttributeError: 'LoggingManager' object has no attribute '_is_configured'`, running `docker compose restart chat-service graph-service` left the bug intact and the containers kept exiting with code 1.
- Root cause: the service Dockerfiles bake `shared/` into the image at build time, so the file inside the container is frozen at the moment the image was built. `restart` re-runs the same CMD against the same immutable image layers — it never re-reads host files.
- **Lines of Code (Mistake)** — `backend/services/chat/Dockerfile`:
```dockerfile
# 3. Copy the shared library
COPY backend/shared ./shared        # baked in at build time
...
RUN uv sync --frozen --no-dev --package chat
CMD ["uv", "run", "chat-service"]
```
- And the failed iteration command:
```bash
# Edited aton_logging.py on host, then:
docker compose restart chat-service graph-service   # ← no effect, image is unchanged
```

**Impact**:
- Wasted iteration time chasing a bug that was already fixed on disk.
- Misleading: the host file looks right, the container behavior looks wrong, no obvious signal that they are out of sync.
- Same failure mode applies to `docker compose watch` alone when (a) containers are already Exited (watch has no live target to sync into), or (b) the bug crashes the process during module import before any sync event fires, or (c) the `develop.watch` rule is `sync` rather than `sync+restart`, so the new file lands in the container but the long-running Python process never re-imports it.

**Fix**:
- Rebuild the image so the corrected source is baked back in, then start fresh:
```bash
docker compose up -d --build chat-service graph-service
```
- For the iterative dev loop afterwards, upgrade the watch rules to `sync+restart` so shared-library edits actually re-trigger import:
```yaml
# docker-compose.yml — services.chat-service.develop.watch (and graph-service)
- action: sync+restart        # was: sync
  path: ./backend/shared/src
  target: /app/shared/src
```
- Alternatively, add a `docker-compose.override.yml` bind-mount so plain `restart` is enough during development:
```yaml
services:
  chat-service:
    volumes:
      - ./backend/shared/src:/app/shared/src
  graph-service:
    volumes:
      - ./backend/shared/src:/app/shared/src
```

**Prevention**:
- Mental model: **Docker images are immutable. `restart` ≠ "pick up host edits".** Any source change baked in via `COPY` requires `--build`, a bind-mount, or an active `docker compose watch` session targeting a *running* container.
- Decision tree when a host-side fix does not take effect in Docker:
  1. Is the file shipped via `COPY` in the Dockerfile? → needs `--build` or bind-mount.
  2. Is the container running (`docker compose ps`)? → if Exited, watch cannot help; rebuild or bind-mount first.
  3. Is the watch rule `sync+restart` and is `docker compose watch` (or `up --watch`) actually active? → plain `sync` only copies the file; the Python process won't re-import on its own.
- See [CLAUDE.md → Docker Iteration Loop](./CLAUDE.md#docker-iteration-loop-important) for the canonical workflow.
