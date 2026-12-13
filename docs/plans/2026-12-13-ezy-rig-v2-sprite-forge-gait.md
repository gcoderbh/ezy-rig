# Ezy-Rig v2: `agent-sprite-forge` Integration + Zero-Drift Gait IK Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrate `agent-sprite-forge` (`forge_doctor` + real `video2dsprite` SSE pipeline) and a `codeart2d`-inspired Zero-Drift Gait IK generator + `travel.png` verifier into Ezy-Rig v2, then upgrade `Ghibli Knight Pro (OpenBone)`'s `run` (16f) and `attack_slash` animations and verify end-to-end.

**Architecture:** Add a dedicated `sprite_forge_bridge.py` service + `routers/sprite_forge.py` SSE router invoking the real `~/.claude/skills` Python scripts via `sys.executable` (`uv` venv with `scipy`), add `openbone_gait.py` + `routers/openbone_gait.py` (keeping `routers/openbone.py` strictly <= 500 lines) for mathematically grounded 0.0px-drift IK gaits and `travel.png` verification strips, and wire a 4th Thai dark-mode tab (`SpriteForgeTab`) + OpenBone Gait IK panel in the React frontend.

**Tech Stack:** FastAPI, Pydantic v2, Python 3.12 (`uv`, `numpy`, `Pillow`, `scipy`), React 19 + TypeScript + Tailwind CSS + Zustand, OpenBone MCP (`pnpm exec tsx`), `agent-sprite-forge` CLI scripts, Playwright.

## Global Constraints

- **File size ceiling:** Every source file in `backend/app/` and `frontend/src/` MUST remain strictly `<= 500` lines.
- **Barrel exports:** Every multi-file frontend directory (`frontend/src/components/spriteforge/`, `frontend/src/components/openbone/`, etc.) MUST expose `index.ts`.
- **Thai-primary dark-mode UI:** Matches existing Ezy-Rig v2 `zinc-950` / `indigo` styling.
- **Localhost security:** `127.0.0.1` bind, strict `<WORKSPACE_ROOT>` path validation via `safe_resolve`, argument arrays (`shell=False`), clean subprocess cancellation via `JobRegistry`.
- **SciPy in venv:** `scipy>=1.11` added to `backend/pyproject.toml` and installed via `uv sync`.

## Review Focus

1. **Path traversal / bad filenames** in `upload-clip`, `clip_filename`, and `apply-gait` `filename` → rejected with HTTP 400 via `sanitize_filename` / `safe_resolve`.
2. **Missing `agent-sprite-forge` dir or `forge_doctor` failure** → returns `available: false` with clear `error` instead of crashing `/api/engines/status` or `/api/sprite-forge/doctor`.
3. **Unreachable IK stride (`sqrt(h^2 + e^2) >= L * 0.985`)** → `openbone_gait.py` automatically clamps/scales stride or lowers stance hip so `ik_clamps == 0` and never produces NaN/straight-leg lock.
4. **One-shot vs loop actions in `video-to-sprite/stream`** → `idle|walk|run` routes to `gait_loop.py select`; `attack|jump|hurt` routes to `retime.py --range 0:N --policy oneshot`; `hibit` finish never passes `--colour-lock`.
5. **Existing `openbone.py` line ceiling (497 lines)** → put `apply-gait` in `backend/app/routers/openbone_gait.py` so `openbone.py` remains `< 500` lines.

---

### Task 1: Environment & `agent-sprite-forge` Backend (`sprite_forge_bridge.py`, `routers/sprite_forge.py`)

**Files:**
- Modify: `backend/pyproject.toml` (add `scipy>=1.11`)
- Modify: `backend/app/config.py` (add `sprite_forge_dir: Path`)
- Modify: `backend/app/models.py` (add `SpriteForgeStatus`, `SpriteForgeVideoRequest`, `OpenBoneGaitRequest`, update `EngineStatusResponse`)
- Modify: `backend/app/services/engine_health.py` (add `probe_sprite_forge`)
- Create: `backend/app/services/sprite_forge_bridge.py` (`<= 450` lines)
- Create: `backend/app/routers/sprite_forge.py` (`<= 300` lines)
- Modify: `backend/app/main.py` (register `sprite_forge.router`)
- Test: `backend/tests/test_sprite_forge.py`

**Interfaces:**
- `probe_sprite_forge(settings: Settings) -> SpriteForgeStatus`
- `build_video_to_sprite_stages(...) -> list[ForgeStageSpec]`
- `GET /api/sprite-forge/doctor`
- `POST /api/projects/{project_id}/sprite-forge/upload-clip`
- `POST /api/projects/{project_id}/sprite-forge/video-to-sprite/stream` (SSE: `stage`, `log`, `result`, `done`, `error`, `cancelled`)

- [ ] **Step 1:** Add `scipy>=1.11` to `backend/pyproject.toml` and run `cd backend && uv sync`.
- [ ] **Step 2:** Write unit tests in `backend/tests/test_sprite_forge.py` covering `forge_doctor.py` JSON parsing, missing dir fallback, path traversal rejection, and exact CLI argv generation for `hd`/`pixel`/`hibit` and loop/oneshot actions.
- [ ] **Step 3:** Implement `config.py`, `models.py`, `engine_health.py`, `sprite_forge_bridge.py`, `routers/sprite_forge.py`, and wire into `main.py`.
- [ ] **Step 4:** Run `cd backend && uv run pytest tests/test_sprite_forge.py tests/test_engine_health.py -v`.

---

### Task 2: Zero-Drift Gait IK Generator + `travel.png` Verifier (`openbone_gait.py`, `routers/openbone_gait.py`)

**Files:**
- Create: `backend/app/services/openbone_gait.py` (`<= 450` lines)
- Create: `backend/app/routers/openbone_gait.py` (`<= 220` lines)
- Modify: `backend/app/main.py` (register `openbone_gait.router`)
- Test: `backend/tests/test_openbone_gait.py`

**Interfaces:**
- `generate_zero_drift_gait(doc: dict[str, Any], params: GaitParams) -> GaitBuildResult`
- `render_travel_verification_strip(frame_images: list[Image.Image], stride_px: float, planted_flags: list[tuple[bool, bool]], ankle_positions_px: list[tuple[tuple[float, float], tuple[float, float]]], out_path: Path) -> None`
- `POST /api/projects/{project_id}/openbone/apply-gait`

- [ ] **Step 1:** Write unit tests in `backend/tests/test_openbone_gait.py` verifying reachability safety (`sqrt(h^2 + e^2) < L * 0.985` → `ik_clamps == 0`), exact `0.0px` planted-foot world drift (`x_local + stride * t == const`), opposing leg phase symmetry (`phase + 0.5`), and `travel.png` image generation.
- [ ] **Step 2:** Implement `openbone_gait.py` (2-bone IK chain auto-detection, exact reachability solver, planted-foot constant-velocity stance, athletic swing arc with heel lift and toe roll, double-bounce hip, forward torso lean + head stabilization, energetic arm counter-swing + sword follow-through, `travel.png` renderer).
- [ ] **Step 3:** Implement `routers/openbone_gait.py` calling `OpenBoneMcpClient` to render `run_sheet.png`, `travel.png`, and `run.gif` after applying the gait clip to `.obone`.
- [ ] **Step 4:** Run `cd backend && uv run pytest tests/test_openbone_gait.py -v`.

---

### Task 3: Frontend Thai UI (`SpriteForgeTab` + `TopBar` badge + `OpenBoneTab` Gait IK Panel)

**Files:**
- Modify: `frontend/src/types/studio.ts`
- Modify: `frontend/src/lib/api.ts`
- Modify: `frontend/src/components/layout/TopBar.tsx` (add `Sprite Forge` badge)
- Create: `frontend/src/components/spriteforge/SpriteForgeTab.tsx` (`<= 380` lines)
- Create: `frontend/src/components/spriteforge/SpriteForgeResultCard.tsx` (`<= 160` lines)
- Create: `frontend/src/components/spriteforge/index.ts`
- Create: `frontend/src/components/openbone/OpenBoneGaitPanel.tsx` (`<= 180` lines)
- Modify: `frontend/src/components/openbone/OpenBoneTab.tsx` (mount `OpenBoneGaitPanel`, stay `<= 420` lines)
- Modify: `frontend/src/components/openbone/index.ts`
- Modify: `frontend/src/App.tsx` (add 4th tab `วิดีโอเป็นสไปรต์ (Sprite Forge)`)
- Modify: `frontend/src/__tests__/App.test.tsx`

- [ ] **Step 1:** Add TypeScript types (`SpriteForgeStatus`, `SpriteForgeDoctorResponse`, `OpenBoneGaitResponse`, `StudioTab` 4th value) and API methods.
- [ ] **Step 2:** Add `Sprite Forge` health pill to `TopBar.tsx`.
- [ ] **Step 3:** Build `SpriteForgeTab.tsx` + `SpriteForgeResultCard.tsx` + `index.ts` barrel and mount as 4th tab in `App.tsx`.
- [ ] **Step 4:** Build `OpenBoneGaitPanel.tsx` and mount inside `OpenBoneTab.tsx`.
- [ ] **Step 5:** Update `App.test.tsx` and run `cd frontend && npm test -- --run && npm run build`.

---

### Task 4: Upgrade `Ghibli Knight Pro (OpenBone)` Animations + Real E2E Verification + Push

- [ ] **Step 1:** Apply Zero-Drift Gait IK to `ghibli_knight.obone` (`run`, 16 frames @ 16 FPS) and upgrade `attack_slash` with deep anticipation crouch, explosive 160° broadsword cleave, cape whip, and recovery.
- [ ] **Step 2:** Re-export Godot 4 bundles (`.zip`, `.obone`, `.obonb`) and save `v3_knight_run16_sheet.png`, `v3_knight_run_travel.png`, `v3_knight_run.gif`, `v3_knight_attack.gif` to scratch.
- [ ] **Step 3:** Visually inspect `v3_knight_run16_sheet.png` and `v3_knight_run_travel.png` via `read_file`; tune until genuinely wide-stride, athletic, grounded, and non-shuffling.
- [ ] **Step 4:** Run real `agent-sprite-forge` (`video2dsprite`) live E2E test with an `ffmpeg`-encoded `#FF00FF` `.mp4` clip through `POST /api/projects/{id}/sprite-forge/video-to-sprite/stream`.
- [ ] **Step 5:** Run full `pytest`, `ruff check`, `vitest`, `npm run build`, `<= 500` line-count audit, and 2× Retina Playwright walkthrough across all 4 tabs (`v3-spriteforge-tab.png`).
- [ ] **Step 6:** Commit cleanly and push to `origin/main`.
