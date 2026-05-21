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

---

## 2. [DOCKER-02] Iteration Loop - Used `docker cp` as a workaround instead of restarting the stack with `--watch`

**Problem**:
- While fixing a RAG path bug in `backend/shared/src/shared/config.py`, edited the file on the host and then ran `docker restart web-chat-service-1` to validate. The runtime error persisted because the container was started via `sudo docker compose up` (no `--watch`), so the host edit never synced into the running container.
- Instead of stopping the stack and restarting it correctly with `docker compose up --watch`, used `docker cp` to push the corrected `config.py` into the running container, then restarted just that container. The fix appeared to work, but the in-container state was now diverged from any image rebuild path.
- Root cause of the agentic mistake: did not check whether `--watch` was active before assuming host edits would propagate. Skipped the diagnostic "how was the stack started?" question entirely.
- **Lines of Code (Mistake)** — the band-aid sequence:
```bash
# Edited config.py on host, then:
docker restart web-chat-service-1                # ← edit didn't sync, container has stale config.py
# Diagnosed the no-sync, then patched the live container directly:
docker cp .../config.py web-chat-service-1:/app/shared/src/shared/config.py
docker restart web-chat-service-1
```

**Impact**:
- The fix lives only inside the running container's writable layer. Any future `docker compose up --build` or `docker compose down && up` rebuilds the image from the host source — which IS correct now, so this happens to be safe — but if the host source had drifted, `docker cp` would have masked the divergence until a rebuild silently reverted the change.
- Sets a bad pattern: future agents reading the session may learn "when host edit doesn't propagate, use `docker cp`" instead of "use the documented `--watch` workflow."
- Wasted an iteration cycle (restart → still broken → diagnose env vs file mismatch → docker cp → restart again) that a single `docker compose down && docker compose up --watch` would have resolved.

**Fix**:
- Before editing a host file expecting it to propagate, verify the iteration loop:
```bash
docker compose ps                           # is the container even up?
ps -ef | grep "compose.*watch"              # is `--watch` running, or just `up`?
```
- If `--watch` is not active, restart the stack properly instead of patching the container:
```bash
docker compose down
docker compose up --watch                   # host edits to watch.path now sync into the container
```
- If a one-shot validation is needed without restarting (e.g., the user has long-running state in other containers), explicitly call out that `docker cp` is a temporary band-aid and follow up with a clean rebuild:
```bash
docker cp <host-file> <container>:<path>    # band-aid only
docker compose up -d --build <service>      # canonical fix afterwards
```

**Prevention**:
- Mental model: **Before relying on a host edit to take effect in Docker, prove the propagation channel is active.** The three valid channels are: (a) `--build`, (b) bind-mount volumes, (c) `docker compose up --watch` with `sync+restart`. `docker restart` alone is NOT a channel.
- Diagnostic order when "host fix didn't apply":
  1. `docker compose ps` — is the container running?
  2. How was it started? `up`, `up -d`, `up --watch`? Only `--watch` propagates host edits.
  3. `docker exec <c> cat <path>` — is the in-container file actually updated?
  4. Only after (1)–(3) decide between rebuild vs. restart with `--watch` vs. bind-mount.
- Do NOT reach for `docker cp` as the first response. It papers over the real iteration-loop misconfiguration and trains a fragile habit.
- Cross-ref [DOCKER-01](#1-docker-01-image-layer---docker-compose-restart-does-not-pick-up-host-source-edits): same root mental model (images are immutable), but DOCKER-01 catches the issue from the "I rebuilt wrong" angle, DOCKER-02 catches it from the "I patched wrong" angle.
