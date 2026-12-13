# Ezy-Rig v2 (Path B) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Ezy-Rig v2 as a lean, localhost-first Thai-primary Studio Orchestrator integrating `aldegad/sprite-gen`, `UXCentury/open-bone` (155-tool MCP + Web Editor), and `agy` CLI.

**Architecture:** Thin FastAPI backend (`backend/app/`) with strict workspace path guards, async subprocess SSE bridges (`sprite-gen`, `agy`), and an async stdio JSON-RPC 2.0 MCP client for OpenBone; paired with a modular React + TypeScript + Tailwind + Zustand dark-mode Thai UI (`frontend/src/`). Upstream engines stay gitignored under `engines/` (OpenBone) or pinned in `backend/pyproject.toml` (`sprite-gen`) and are bootstrapped by `scripts/setup.sh`.

**Tech Stack:** Python 3.12 (`uv`, FastAPI, uvicorn, pydantic, Pillow, httpx, pytest, ruff), `sprite-gen` (pinned git dep), Node 24 + `pnpm` (`@openbone/mcp`, `@openbone/editor`), React 19 + TypeScript + Vite + Tailwind CSS + Zustand + Vitest.

**Spec:** `docs/specs/2026-12-13-ezy-rig-v2-orchestrator.md`

## Global Constraints

- **File size ceiling:** Every source file in `backend/app/` and `frontend/src/` MUST be strictly `<= 500` lines.
- **Barrel exports:** Every multi-file feature directory in `frontend/src/` MUST expose an `index.ts` barrel export.
- **Thai-primary dark-mode UI:** Thai labels with standard English gamedev terms (`OpenBone`, `MCP`, `Weighted Mesh`, `IK`, `Physics`, `State Machine`, `Godot .tres/.tscn`, `pixel_unfake`, `Decontam`).
- **Localhost security:** FastAPI binds to `127.0.0.1` by default; all workspace paths sanitized via `Path.resolve().is_relative_to(WORKSPACE_ROOT)`; subprocesses use argument arrays (`shell=False`); `agy` CLI ALWAYS places `--dangerously-skip-permissions` BEFORE `-p=<prompt>` and attaches the prompt via `-p=<prompt>`.
- **Licensing & Git hygiene:** `THIRD_PARTY_NOTICES.md` attributes `UXCentury/open-bone` (MIT) and `aldegad/sprite-gen` (Apache-2.0); `engines/` and `workspace_data/` are gitignored; pinned upstream SHAs (`aldegad/sprite-gen@42a5a497358b1647b2ac6d5b1a80d3dffdcaacf4`, `UXCentury/open-bone@7664cbd398d641157947ba837c46ec839e4a5039`) in `scripts/setup.sh` and `backend/pyproject.toml`.

## Review Focus

1. **Path traversal on file/project/tool endpoints:** Any `../` or absolute path outside `workspace_data/projects/<id>/` in file serving, ref uploads, `sprite-gen` run names, or `openbone/call-tool` path args MUST be rejected with HTTP `400` (pinned in Task 1 & Task 3 tests).
2. **`agy` CLI argument ordering & attached prompt:** Prompt strings starting with `-` or containing spaces/Thai characters MUST be passed as `-p=<prompt>` with `--dangerously-skip-permissions` placed strictly before `-p=...` and `shell=False` (pinned in Task 4 tests).
3. **Subprocess & MCP orphan process cleanup:** Cancelling a job (`POST /api/jobs/{job_id}/cancel`) or closing `OpenBoneMcpClient` MUST terminate child processes cleanly without leaking zombies (pinned in Task 2 & Task 3 tests).
4. **Godot 4 `.tres`/`.tscn` texture filter & `res://` mount safety:** `pixel_art` MUST emit `texture_filter = 1` (`NEAREST`), `ghibli_2d` MUST emit `texture_filter = 2` (`LINEAR`), and `res://` mount paths must normalize leading/trailing slashes and reject `..` (pinned in Task 2 tests).
5. **OpenBone MCP health probe isolation:** `GET /api/engines/status` MUST launch OpenBone MCP with `--no-bridge` so health checks never collide with port `7717` or hang when Editor is running (pinned in Task 1 & Task 3 tests).

---

### Task 1: Workspace Scaffolding, Engine Bootstrap & Backend Core

**Files:**
- Create: `.gitignore`
- Create: `THIRD_PARTY_NOTICES.md`
- Create: `scripts/setup.sh`
- Create: `backend/pyproject.toml`
- Create: `backend/app/__init__.py`
- Create: `backend/app/config.py`
- Create: `backend/app/security.py`
- Create: `backend/app/models.py`
- Create: `backend/app/services/__init__.py`
- Create: `backend/app/services/project_store.py`
- Create: `backend/app/services/engine_health.py`
- Create: `backend/app/services/job_registry.py`
- Create: `backend/app/routers/__init__.py`
- Create: `backend/app/routers/engines.py`
- Create: `backend/app/routers/projects.py`
- Create: `backend/app/main.py`
- Test: `backend/tests/test_security_and_projects.py`
- Test: `backend/tests/test_engine_health.py`

**Interfaces:**
- Consumes: None (foundation task).
- Produces:
  - `Settings` / `get_settings()` in `backend/app/config.py` (`workspace_root`, `engines_root`, `openbone_dir`, `agy_bin`, `agy_default_model`, `openbone_editor_url`, `openbone_bridge_port`)
  - `safe_resolve(base: Path, rel: str) -> Path`, `validate_slug(value: str) -> str`, `assert_within(base: Path, target: Path) -> Path` in `backend/app/security.py`
  - `ProjectStyle`, `ProjectMeta`, `RefItem`, `EngineStatusResponse` in `backend/app/models.py`
  - `ProjectStore` in `backend/app/services/project_store.py` (`list_projects`, `create_project`, `get_project`, `delete_project`, `project_dir`, `list_refs`, `save_ref`, `delete_ref`)
  - `JobRegistry` in `backend/app/services/job_registry.py` (`register(job_id, proc)`, `cancel(job_id) -> bool`, `unregister(job_id)`)
  - `create_app() -> FastAPI` in `backend/app/main.py`

- [ ] **Step 1: Create `.gitignore`, `THIRD_PARTY_NOTICES.md`, `scripts/setup.sh`, and `backend/pyproject.toml`**
  - `.gitignore` ignores `engines/`, `workspace_data/`, `.venv/`, `backend/.venv/`, `frontend/node_modules/`, `frontend/dist/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, `.superpowers/`.
  - `THIRD_PARTY_NOTICES.md` attributes `UXCentury/open-bone` (MIT) and `aldegad/sprite-gen` (Apache-2.0) with exact pinned SHAs and license summaries.
  - `scripts/setup.sh` (chmod +x) clones/checks out `UXCentury/open-bone` at `7664cbd398d641157947ba837c46ec839e4a5039` into `engines/open-bone`, runs `pnpm install --frozen-lockfile`, runs `cd backend && uv sync`, and installs frontend deps if `frontend/package.json` exists.
  - `backend/pyproject.toml` pins `requires-python = ">=3.12"`, `fastapi`, `uvicorn[standard]`, `python-multipart`, `httpx`, `pillow`, `pydantic`, `sprite-gen @ git+https://github.com/aldegad/sprite-gen.git@42a5a497358b1647b2ac6d5b1a80d3dffdcaacf4`, and dev deps `pytest`, `pytest-asyncio`, `ruff`. Run `cd backend && uv sync`.

- [ ] **Step 2: Write failing tests in `backend/tests/test_security_and_projects.py` and `backend/tests/test_engine_health.py`**
  - `test_safe_resolve_blocks_traversal`: asserts `safe_resolve(tmp_path, "../secret")` and `safe_resolve(tmp_path, "/etc/passwd")` raise `ValueError`.
  - `test_project_crud_and_refs`: via `TestClient(create_app())` with isolated `workspace_root`, creates a `pixel_art` project, uploads a PNG ref with `is_master_blueprint=true`, fetches it via `/api/projects/{id}/files/refs/...`, blocks traversal `../../project.json` with `400`, deletes ref & project.
  - `test_job_registry_cancel`: registers a dummy subprocess, calls `POST /api/jobs/{job_id}/cancel`, verifies `200` and process terminated; unknown job returns `404`.
  - `test_engine_health_uses_no_bridge_and_returns_schema`: mocks subprocess/http probes and asserts `GET /api/engines/status` returns `agy`, `sprite_gen`, `openbone_mcp` (verifying `--no-bridge` flag passed), and `openbone_editor`.

- [ ] **Step 3: Run tests to verify RED**
  - Run: `cd backend && uv run pytest tests/test_security_and_projects.py tests/test_engine_health.py -v`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'app'`).

- [ ] **Step 4: Implement backend core (`config.py`, `security.py`, `models.py`, `project_store.py`, `engine_health.py`, `job_registry.py`, `routers/engines.py`, `routers/projects.py`, `main.py`)**
  - `engine_health.py` probes:
    1. `agy --version` (binary from `settings.agy_bin`)
    2. `sprite-gen --help` (via `sys.executable -m sprite_gen.cli --help` or `shutil.which("sprite-gen")`)
    3. `OpenBone MCP` via async stdio JSON-RPC `initialize` + `tools/list` using `["pnpm", "exec", "tsx", "packages/mcp/src/bin.ts", "--no-bridge"]` in `settings.openbone_dir` (10s timeout, cleanly terminates process)
    4. `OpenBone Editor` via `httpx.AsyncClient(timeout=2.0).get(settings.openbone_editor_url)`
  - `main.py` configures CORS for `http://127.0.0.1:5173` and `http://localhost:5173`, wires routers, and exposes `POST /api/jobs/{job_id}/cancel`.

- [ ] **Step 5: Run tests + ruff lint (GREEN) and commit**
  - Run: `cd backend && uv run pytest -v && uv run ruff check .`
  - Expected: All tests pass, ruff 0 errors.
  - Commit: `feat: scaffold workspace, engine setup script, and backend core`

---

### Task 2: Real `sprite-gen` CLI SSE Bridge & Godot 4 `.tres`/`.tscn` Exporter

**Files:**
- Create: `backend/app/services/spritegen_bridge.py`
- Create: `backend/app/services/godot_spriteframes.py`
- Create: `backend/app/routers/spritegen.py`
- Modify: `backend/app/main.py` (include `spritegen.router`)
- Test: `backend/tests/test_spritegen_and_godot.py`

**Interfaces:**
- Consumes: `Settings`, `safe_resolve`, `validate_slug`, `ProjectStore`, `JobRegistry` from Task 1.
- Produces:
  - `build_spritegen_args(...)` and `stream_spritegen_command(args, cwd, job_id, registry)` in `backend/app/services/spritegen_bridge.py`
  - `CurationServerManager` (`start(run_dir) -> dict`, `stop(project_id) -> dict`, `status(project_id) -> dict`) in `backend/app/services/spritegen_bridge.py`
  - `export_godot_spriteframes_zip(run_dir: Path, out_zip: Path, character_id: str, style: str, res_mount: str = "res://assets/sprites") -> dict` in `backend/app/services/godot_spriteframes.py`
  - Router endpoints under `/api/projects/{project_id}/spritegen/*` in `backend/app/routers/spritegen.py`

- [ ] **Step 1: Write failing tests in `backend/tests/test_spritegen_and_godot.py`**
  - `test_build_prepare_args_pixel_unfake_and_safe_paths`: verifies `--fit-pixel-unfake` vs `--no-fit-pixel-unfake` and rejects `../` run names.
  - `test_build_gen_set_uses_antigravity_provider`: asserts `["sprite-gen", "gen-set", "--run-dir", ..., "--provider", "antigravity"]` (or python `-m sprite_gen.cli`).
  - `test_godot_exporter_pixel_art_and_ghibli_filters`: creates a synthetic `manifest.json` + `sprite-sheet-alpha.png` (2 states, 2 frames each), exports for `pixel_art` and `ghibli_2d`, unzips and asserts:
    - `.tres` has `[gd_resource type="SpriteFrames" format=3]` and valid `AtlasTexture` `region = Rect2(...)` entries matching manifest frames.
    - `.tscn` has `[gd_scene format=3]`, `AnimatedSprite2D`, `texture_filter = 1` for `pixel_art` and `texture_filter = 2` for `ghibli_2d`, normalized `res://...` paths.
    - `res_mount` containing `..` raises `ValueError`.
  - `test_spritegen_sse_stream_and_cancel`: streams a real short command or mocked subprocess over `POST /api/projects/{id}/spritegen/extract`, verifies SSE `job_start`, `log`, `done` events and `JobRegistry` registration/cleanup.

- [ ] **Step 2: Run tests to verify RED**
  - Run: `cd backend && uv run pytest tests/test_spritegen_and_godot.py -v`
  - Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `spritegen_bridge.py`, `godot_spriteframes.py`, `routers/spritegen.py`, and wire into `main.py`**
  - Use `[sys.executable, "-m", "sprite_gen.cli", ...]` with `shell=False` so it always runs in the active `uv` venv.
  - Support both `manifest.json` (`frame_layout` / `states` / `animations` shapes from `sprite-gen`) AND fallback to extracted PNG frames in `frames/<state>/*.png` when composing Godot 4 `SpriteFrames`.
  - `CurationServerManager` picks a free localhost port on `127.0.0.1`, starts `sprite-gen curation --run-dir <dir> --host 127.0.0.1 --port <port> --no-open`, and cleanly terminates on `stop()` or app shutdown.

- [ ] **Step 4: Run tests + ruff lint (GREEN) and commit**
  - Run: `cd backend && uv run pytest -v && uv run ruff check .`
  - Expected: All tests pass, ruff 0 errors.
  - Commit: `feat: add sprite-gen CLI SSE bridge and Godot 4 SpriteFrames exporter`

---

### Task 3: Real OpenBone Stdio MCP Client & Power-Action API

**Files:**
- Create: `backend/app/services/openbone_mcp.py`
- Create: `backend/app/routers/openbone.py`
- Modify: `backend/app/main.py` (include `openbone.router`)
- Test: `backend/tests/test_openbone_mcp.py`

**Interfaces:**
- Consumes: `Settings`, `safe_resolve`, `assert_within`, `ProjectStore` from Task 1.
- Produces:
  - `OpenBoneMcpClient` (async context manager: `list_tools()`, `call_tool(name, arguments)`, `close()`) in `backend/app/services/openbone_mcp.py`
  - `sanitize_tool_paths(arguments: dict, project_dir: Path) -> dict` in `backend/app/services/openbone_mcp.py`
  - Router endpoints under `/api/openbone/tools` and `/api/projects/{project_id}/openbone/*` in `backend/app/routers/openbone.py`:
    - `GET /api/openbone/tools`
    - `POST /api/projects/{id}/openbone/new`
    - `POST /api/projects/{id}/openbone/import-parts`
    - `POST /api/projects/{id}/openbone/autorig`
    - `POST /api/projects/{id}/openbone/render`
    - `POST /api/projects/{id}/openbone/export-godot`
    - `POST /api/projects/{id}/openbone/call-tool`

- [ ] **Step 1: Write failing tests in `backend/tests/test_openbone_mcp.py`**
  - `test_sanitize_tool_paths_blocks_escape`: verifies `path`, `out`, `file`, `image` arguments outside `project_dir` raise `ValueError`, while relative/inside paths resolve cleanly inside `project_dir`.
  - `test_mcp_client_jsonrpc_roundtrip_and_cleanup`: launches a tiny Python fake JSON-RPC stdio echo server, verifies `initialize`, `notifications/initialized`, `tools/list`, `tools/call`, and asserts child process exits cleanly on `close()`.
  - `test_openbone_power_endpoints`: mocks `OpenBoneMcpClient` on FastAPI `TestClient` and verifies `/new`, `/import-parts`, `/autorig` (with `trace_mesh`, `auto_weights`, `ik`, `physics` flags), `/render` (saves base64 PNG from `render_frame` to `openbone/renders/` and returns preview URL), `/export-godot`, and `/call-tool` (400 on path escape).

- [ ] **Step 2: Run tests to verify RED**
  - Run: `cd backend && uv run pytest tests/test_openbone_mcp.py -v`
  - Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `openbone_mcp.py`, `routers/openbone.py`, and wire into `main.py`**
  - `OpenBoneMcpClient` communicates over newline-delimited JSON-RPC 2.0 stdio with `["pnpm", "exec", "tsx", "packages/mcp/src/bin.ts", "--project", str(obone_path), "--no-bridge"]` (or live bridge when requested).
  - `/render` handles `render_frame` (extracts base64 `image/png` content block, writes to `openbone/renders/<ts>.png`, returns `{preview_url, rel_path, mime_type}`) and `render_gif` (passes `out` inside `openbone/renders/<ts>.gif` and returns `{preview_url, rel_path, mime_type}`).
  - `/export-godot` supports `mode="spritesheet"` (`export_file` with `format="spritesheet", engine="godot", transparent=True`) and `mode="obone"` (`format="obone", embed=True`) or `mode="obonb"` (`format="obonb", pack=True`), writing inside `exports/` and returning `{download_url, rel_path, size_bytes}`.

- [ ] **Step 4: Run tests + ruff lint (GREEN) and commit**
  - Run: `cd backend && uv run pytest -v && uv run ruff check .`
  - Expected: All tests pass, ruff 0 errors.
  - Commit: `feat: add OpenBone stdio MCP client and power-action endpoints`

---

### Task 4: Real `agy` CLI AI Orchestrator SSE Service

**Files:**
- Create: `backend/app/services/agy_orchestrator.py`
- Create: `backend/app/routers/orchestrator.py`
- Modify: `backend/app/main.py` (include `orchestrator.router`)
- Test: `backend/tests/test_agy_orchestrator.py`

**Interfaces:**
- Consumes: `Settings`, `ProjectStore`, `JobRegistry` from Task 1.
- Produces:
  - `build_agy_command(agy_bin, model, project_dir, prompt, resume_id=None) -> list[str]` in `backend/app/services/agy_orchestrator.py`
  - `build_orchestrator_prompt(project_meta, project_dir, refs, user_message, attached_refs) -> str` in `backend/app/services/agy_orchestrator.py`
  - `parse_agy_stream_line(line: str) -> list[dict]` in `backend/app/services/agy_orchestrator.py`
  - `POST /api/projects/{project_id}/orchestrator/chat` (SSE) in `backend/app/routers/orchestrator.py`

- [ ] **Step 1: Write failing tests in `backend/tests/test_agy_orchestrator.py`**
  - `test_build_agy_command_ordering_and_attached_prompt`: asserts `--dangerously-skip-permissions` appears BEFORE `-p=<prompt>`, prompt is attached (`arg.startswith("-p=")`), works with Thai text and leading `-` characters, includes `--output-format stream-json`, `--model`, `--add-dir`, and optional `--resume`.
  - `test_build_orchestrator_prompt_includes_engines_and_blueprint`: asserts prompt mentions `master_blueprint`, `sprite-gen` (`--provider antigravity`), OpenBone MCP (`render_frame`/`render_gif`), and user message.
  - `test_parse_agy_stream_line_normalizes_events`: tests `system/init` -> `session_init`, assistant text -> `assistant_delta`, tool use -> `tool_status`, result -> `done`.
  - `test_orchestrator_chat_sse_endpoint`: mocks subprocess stream yielding JSON lines and asserts SSE delivers `session_init`, `assistant_delta`, `done` and cleans up `JobRegistry`.

- [ ] **Step 2: Run tests to verify RED**
  - Run: `cd backend && uv run pytest tests/test_agy_orchestrator.py -v`
  - Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `agy_orchestrator.py`, `routers/orchestrator.py`, and wire into `main.py`**
  - Stream stdout line-by-line asynchronously, emit normalized SSE frames (`event: <type>\ndata: <json>\n\n`), detect newly created PNG/GIF files mentioned or present in `renders/`/`exports/` as `artifact_preview`, and emit `cancelled` if terminated via `JobRegistry`.

- [ ] **Step 4: Run tests + ruff lint (GREEN) and commit**
  - Run: `cd backend && uv run pytest -v && uv run ruff check .`
  - Expected: All tests pass, ruff 0 errors.
  - Commit: `feat: add agy CLI AI orchestrator SSE service`

---

### Task 5: Thin Thai-Primary React Studio UI + Dev Launcher & README

**Files:**
- Create: `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/index.html`, `frontend/src/index.css`, `frontend/src/main.tsx`
- Create: `frontend/src/types/index.ts`, `frontend/src/types/studio.ts`
- Create: `frontend/src/lib/index.ts`, `frontend/src/lib/api.ts`, `frontend/src/lib/sse.ts`
- Create: `frontend/src/store/index.ts`, `frontend/src/store/studioStore.ts`
- Create: `frontend/src/components/layout/index.ts`, `frontend/src/components/layout/TopBar.tsx`, `frontend/src/components/layout/ProjectSidebar.tsx`
- Create: `frontend/src/components/orchestrator/index.ts`, `frontend/src/components/orchestrator/OrchestratorTab.tsx`
- Create: `frontend/src/components/spritegen/index.ts`, `frontend/src/components/spritegen/SpriteGenTab.tsx`
- Create: `frontend/src/components/openbone/index.ts`, `frontend/src/components/openbone/OpenBoneTab.tsx`
- Create: `frontend/src/App.tsx`
- Create: `frontend/src/__tests__/App.test.tsx`
- Create: `scripts/dev.sh`
- Modify: `README.md`

**Interfaces:**
- Consumes: All backend REST & SSE endpoints from Tasks 1–4 (`/api/engines/status`, `/api/projects/*`, `/api/projects/{id}/spritegen/*`, `/api/projects/{id}/openbone/*`, `/api/projects/{id}/orchestrator/chat`, `/api/jobs/{job_id}/cancel`).
- Produces:
  - Production-buildable Thai-primary React Studio UI (`npm run build`, `npm test -- --run`)
  - `./scripts/dev.sh` launching FastAPI (`127.0.0.1:8000`), OpenBone Editor (`127.0.0.1:5174`), and Vite UI (`127.0.0.1:5173`) with `trap` cleanup
  - Thai + EN `README.md`

- [ ] **Step 1: Scaffold Vite + React + TypeScript + Tailwind + Zustand + Vitest in `frontend/`**
  - Configure Vite dev proxy (`/api` -> `http://127.0.0.1:8000`) and port `5173` on `127.0.0.1`.
  - Install dependencies (`npm install`).

- [ ] **Step 2: Write failing UI tests in `frontend/src/__tests__/App.test.tsx`**
  - Mocks `fetch` for `/api/engines/status` (showing `agy`, `sprite-gen`, `OpenBone MCP` with 155 tools, `OpenBone Editor`) and `/api/projects`.
  - Verifies TopBar renders `Ezy-Rig v2` and all 4 engine health pills.
  - Verifies switching between the 3 Thai tabs:
    1. `AI คุมระบบ (Orchestrator)` — shows 3 workflow preset buttons and chat composer.
    2. `สไปรต์ชีต (sprite-gen)` — shows `Decontam`, `pixel_unfake`, Curation Webview, and Godot 4 `.tres`/`.tscn` export controls.
    3. `ริก 2D โปร (OpenBone)` — shows OpenBone Web Editor link/iframe toggle + Auto-Rig / Mesh / IK / Physics / Render / Godot 4 export controls.

- [ ] **Step 3: Run tests to verify RED**
  - Run: `cd frontend && npm test -- --run`
  - Expected: FAIL (`App.tsx` missing).

- [ ] **Step 4: Implement modular frontend components, barrel exports, `scripts/dev.sh`, and `README.md`**
  - Keep every file under 350 lines (strictly `<= 500` lines).
  - Every multi-file directory under `frontend/src/` has an `index.ts` barrel export.
  - Dark-mode Thai UI with crisp visual hierarchy, inline image/GIF previews, live SSE log panes, and cancel buttons.
  - `scripts/dev.sh` (chmod +x) starts all 3 services cleanly with `trap 'kill ...' INT TERM EXIT`.

- [ ] **Step 5: Run frontend tests + production build (GREEN), verify line-count audit, and commit**
  - Run: `cd frontend && npm test -- --run && npm run build`
  - Expected: All tests pass, Vite build exits 0.
  - Commit: `feat: add Thai-primary React Studio UI, dev launcher, and README`
