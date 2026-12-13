# Ezy-Rig v2 Specification — Thin Thai Studio Orchestrator (Path B)

**Date:** 2026-12-13
**Status:** Approved (Path B)
**Workspace:** `/Users/mbkkprajukk/Documents/poc/ezy-rig`

## 1. Goal & Architecture

Ezy-Rig v2 is a lean, localhost-first **Thai-primary Studio Orchestrator** that connects two open-source 2D animation engines under one unified workspace and AI chat interface, without rebuilding a custom rigging editor from scratch:

1. **`UXCentury/open-bone` (MIT, pinned SHA `7664cbd398d641157947ba837c46ec839e4a5039`)**:
   - Pro 2D skeletal rigging engine & web editor (`apps/editor` on `http://127.0.0.1:5174`), live WebSocket bridge (`127.0.0.1:7717`), and 155-tool stdio MCP server (`pnpm exec tsx packages/mcp/src/bin.ts`).
   - Provides `new_project`, `save_project`, `import_image`, `process_image`, `auto_rig`, `trace_mesh`, `auto_weights`, `add_ik_constraint`, `add_physics_constraint`, `create_state_machine`, `render_frame`, `render_gif`, and `export_file` (native Godot 4 spritesheet `.tres`/`.tscn` ZIP and `.obone`/`.obonb` runtime bundles).
2. **`aldegad/sprite-gen` (Apache-2.0, pinned SHA `42a5a497358b1647b2ac6d5b1a80d3dffdcaacf4`)**:
   - AI 2D spritesheet pipeline installed via `uv` into `backend/`, supporting `prepare`, `gen`, `gen-set` (`--provider antigravity`), `extract` (`--decontam`, `--fit-pixel-unfake` in `prepare`), `compose-atlas`, `cutout`, and local `curation` webview.
3. **`agy` CLI (`/Users/mbkkprajukk/.local/bin/agy`, default model `gemini-4-neon-medium`)**:
   - Multi-turn AI orchestrator driven via `--dangerously-skip-permissions --output-format stream-json --model gemini-4-neon-medium --add-dir <project_dir> [--resume <conv_id>] -p=<prompt>`.

## 2. Global Constraints

- **File size ceiling:** Every source file in `backend/app/` and `frontend/src/` MUST be strictly `<= 500` lines.
- **Barrel exports:** Every multi-file feature directory in `frontend/src/` MUST expose an `index.ts` barrel export.
- **Thai-primary dark-mode UI:** Labels, instructions, and status messages are Thai-primary, keeping standard English gamedev terms (`OpenBone`, `MCP`, `Weighted Mesh`, `IK`, `Physics`, `State Machine`, `Godot .tres/.tscn`, `pixel_unfake`, `Decontam`).
- **Localhost security:**
  - FastAPI binds to `127.0.0.1` by default (port `8000`).
  - Every filesystem path parameter is validated against `<WORKSPACE_ROOT>` (`workspace_data/`) using `Path.resolve().is_relative_to(...)`; traversal or external paths raise HTTP `400`.
  - All subprocesses use argument arrays (`shell=False`).
  - `agy` CLI ALWAYS places `--dangerously-skip-permissions` BEFORE `-p=<prompt>` and attaches the prompt via `-p=<prompt>` (never `-p <prompt>`).
- **Licensing & Hygiene:**
  - `THIRD_PARTY_NOTICES.md` attributes `UXCentury/open-bone` (MIT) and `aldegad/sprite-gen` (Apache-2.0).
  - `engines/` and `workspace_data/` are gitignored and bootstrapped reproducibly by `./scripts/setup.sh` with pinned commit SHAs.

## 3. Workspace Layout (`workspace_data/`)

```
workspace_data/
└── projects/
    └── <project_id>/
        ├── project.json          # id, name, style ("pixel_art" | "ghibli_2d"), created_at, master_blueprint
        ├── refs/                 # uploaded reference images (including master_blueprint)
        ├── spritegen/            # sprite-gen run directories (<run_name>/...)
        ├── openbone/             # character.obone, parts/, renders/, exports/
        └── exports/              # generated Godot 4 .zip packages & downloads
```

## 4. Backend API Surface (`backend/app/`)

### 4.1 Health & Projects (`routers/engines.py`, `routers/projects.py`)
- `GET /api/engines/status`: Live probe returning structured status for:
  - `agy` (binary path, version, available)
  - `sprite_gen` (CLI availability, version)
  - `openbone_mcp` (live stdio `initialize` + `tools/list` with `--no-bridge`, exact tool count, server version)
  - `openbone_editor` (HTTP reachability of `http://127.0.0.1:5174`)
- `GET /api/projects`, `POST /api/projects` (`{name, style: "pixel_art" | "ghibli_2d"}`), `GET /api/projects/{id}`, `DELETE /api/projects/{id}`
- `GET /api/projects/{id}/refs`, `POST /api/projects/{id}/refs` (multipart upload + `is_master_blueprint` flag), `DELETE /api/projects/{id}/refs/{filename}`
- `GET /api/projects/{id}/files/{rel_path:path}`: Safe static file serving scoped strictly inside `workspace_data/projects/{id}/` for previews & downloads.

### 4.2 `sprite-gen` Bridge & Godot 4 Exporter (`services/spritegen_bridge.py`, `services/godot_spriteframes.py`, `routers/spritegen.py`)
- `POST /api/projects/{id}/spritegen/prepare` (SSE): Runs `sprite-gen prepare` with `--out-dir`, `--character-id`, optional `--base-image` (defaults to `master_blueprint`), `--cell-size`, `--style`, `--description`, `--fit-pixel-unfake` / `--no-fit-pixel-unfake`, `--force`.
- `POST /api/projects/{id}/spritegen/gen` (SSE): Runs `sprite-gen gen --provider antigravity` or `sprite-gen gen-set --run-dir <dir> --provider antigravity`.
- `POST /api/projects/{id}/spritegen/extract` (SSE): Runs `sprite-gen extract --run-dir <dir>` with `--decontam {off,auto,palette}`, `--segmentation {components,projection}`, `--allow-slot-fallback`.
- `POST /api/projects/{id}/spritegen/compose-atlas` (SSE): Runs `sprite-gen compose-atlas --run-dir <dir>`.
- `GET /api/projects/{id}/spritegen/runs/{run_name}/frames`: Lists extracted RGBA frames and atlas preview URLs.
- `POST /api/projects/{id}/spritegen/curation/start` & `POST /api/projects/{id}/spritegen/curation/stop`: Launches/stops `sprite-gen curation --run-dir <dir> --host 127.0.0.1 --port <free_port> --no-open` and returns `{url, port, running}`.
- `POST /api/projects/{id}/spritegen/export-godot`: Converts `manifest.json` + `sprite-sheet-alpha.png` (or extracted PNG frames) into a ZIP containing:
  - `<character_id>.tres` (Godot 4 `SpriteFrames` with `AtlasTexture` sub-resources, per-state fps/loop)
  - `<character_id>.tscn` (Godot 4 `AnimatedSprite2D` scene referencing the `.tres`, with `texture_filter = 1` (`TEXTURE_FILTER_NEAREST`) for `pixel_art` or `texture_filter = 2` (`TEXTURE_FILTER_LINEAR`) for `ghibli_2d`, configurable `res://` mount path)
  - Atlas PNG texture.
- `POST /api/jobs/{job_id}/cancel`: Cleanly terminates any running `sprite-gen` or `agy` subprocess job.

### 4.3 OpenBone MCP Client & Power Actions (`services/openbone_mcp.py`, `routers/openbone.py`)
- Async stdio JSON-RPC 2.0 client managing `pnpm exec tsx packages/mcp/src/bin.ts` (`--project <obone_path>`, optional `--no-bridge` or `--bridge-port 7717`).
- `GET /api/openbone/tools`: Grouped live MCP tool catalog.
- `POST /api/projects/{id}/openbone/new`: Creates/saves `.obone` via `new_project` + `save_project`.
- `POST /api/projects/{id}/openbone/import-parts`: Uploads PNG/JPG parts into `openbone/parts/`, invokes `import_image` (and optional `process_image` chroma-key/trim) + attaches to slots on root.
- `POST /api/projects/{id}/openbone/autorig`: Runs `auto_rig` (`ik=True` by default), plus optional `trace_mesh`, `auto_weights`, `add_ik_constraint`, `add_physics_constraint`, and `save_project`.
- `POST /api/projects/{id}/openbone/render`: Runs `render_frame` (returns saved PNG URL) or `render_gif` (returns saved GIF URL).
- `POST /api/projects/{id}/openbone/export-godot`: Runs `export_file` with either `format="spritesheet", engine="godot", transparent=True` (ZIP with `.tres`/`.tscn`) or `format="obone", embed=True` / `format="obonb", pack=True`, returning download URL and metadata.
- `POST /api/projects/{id}/openbone/call-tool`: Generic sanitized MCP tool caller (validates any path-like arguments stay inside the project directory).

### 4.4 `agy` AI Orchestrator (`services/agy_orchestrator.py`, `routers/orchestrator.py`)
- `POST /api/projects/{id}/orchestrator/chat` (SSE):
  - Invokes `/Users/mbkkprajukk/.local/bin/agy --dangerously-skip-permissions --output-format stream-json --model <model> --add-dir <project_dir> [--resume <conv_id>] -p=<full_prompt>`.
  - System context tells `agy` about the project's `master_blueprint` and refs, `sprite-gen` CLI (`--provider antigravity`), OpenBone MCP tools (including visual self-check via `render_frame`/`render_gif`), and workspace paths.
  - Emits normalized SSE events: `session_init`, `assistant_delta`, `tool_status`, `artifact_preview`, `done`, `error`, `cancelled`.

## 5. Frontend Studio UI (`frontend/src/`)

- React 19 + TypeScript + Vite + Tailwind CSS + Zustand, dark slate/zinc palette with crisp accent highlights.
- **Top Bar:** `Ezy-Rig v2` branding + live engine health pills (`agy`, `sprite-gen`, `OpenBone MCP (155 tools)`, `OpenBone Editor` quick-open link/status) + refresh button.
- **Left Sidebar:** Project switcher + create modal (`Pixel Art` / `Ghibli 2D`) + Master Blueprint & Reference Image Library (upload, set blueprint, preview, delete).
- **Tab 1 — `AI คุมระบบ (Orchestrator)`:** Thai multi-turn chat with `agy`, ref attachment toggles, 3 workflow preset buttons (*"เจนสไปรต์ชีตด้วย sprite-gen"*, *"Auto-Rig + Mesh/IK/Physics ใน OpenBone"*, *"ทำคอมโบ State Machine + เรนเดอร์ GIF"*), live SSE stream & cancel button, inline image/GIF preview cards.
- **Tab 2 — `สไปรต์ชีต (sprite-gen)`:** Guided Thai pipeline controls (`prepare` → `gen`/`gen-set` via `agy` → `extract` with `decontam` & `pixel_unfake` toggles → `compose-atlas` → open/stop `sprite-gen` Curation Webview → export Godot 4 `.tres`/`.tscn` ZIP), live SSE log, and extracted frame gallery.
- **Tab 3 — `ริก 2D โปร (OpenBone)`:** Split/tabbed workspace with OpenBone Web Editor (`http://127.0.0.1:5174` iframe + open-in-new-tab button) alongside the Thai **OpenBone MCP Power Panel** (new `.obone`, upload parts, 1-click Auto-Rig + Trace Mesh + Auto-Weights + IK/Physics, `render_frame` / `render_gif` preview, 1-click export Godot 4 `.tres`/`.tscn` or `.obone`).

## 6. Dev Ergonomics

- `./scripts/setup.sh`: Clones/checks out pinned `UXCentury/open-bone` SHA into `engines/open-bone`, runs `pnpm install --frozen-lockfile`, runs `cd backend && uv sync`, runs `cd frontend && npm install`.
- `./scripts/dev.sh`: Starts FastAPI (`127.0.0.1:8000`), OpenBone Editor (`127.0.0.1:5174`), and Ezy-Rig Thai UI (`127.0.0.1:5173`) with `trap` cleanup on exit.
