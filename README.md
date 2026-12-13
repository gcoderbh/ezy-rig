# Ezy-Rig v2 — สตูดิโอแอนิเมชัน 2D ภาษาไทย (Thai-Primary Studio Orchestrator)

Ezy-Rig v2 คือสตูดิโอแอนิเมชัน 2D แบบ localhost-first ที่รวมเอนจินโอเพนซอร์ส 2 ตัวไว้ใต้หน้าจอภาษาไทยและ AI Orchestrator (`agy`) เดียวกัน เพื่อสร้างสไปรต์ชีต ริก 2D ระดับโปร และส่งออกสู่ **Godot 4 (`.tres`/`.tscn`)** ได้ทันที

> **English Summary:** Ezy-Rig v2 is a localhost-first Thai-primary 2D animation studio orchestrator unifying **UXCentury/open-bone** (2D skeletal rigging, Weighted Mesh, IK, Physics, State Machine, 155-tool MCP server), **aldegad/sprite-gen** (AI spritesheet pipeline with `pixel_unfake` & `Decontam`), and **`agy` CLI** multi-turn orchestration.

## เริ่มต้นใช้งานอย่างรวดเร็ว (Quickstart)

### 1. ติดตั้งเอนจินและ Dependencies (ครั้งแรก)
```bash
./scripts/setup.sh
```
สคริปต์นี้จะโคลน `UXCentury/open-bone` (pinned SHA) ลงใน `engines/open-bone`, ซิงค์ Python dependencies ใน `backend/` ด้วย `uv`, และติดตั้ง npm packages ใน `frontend/`

### 2. เปิดใช้งานทุกบริการพร้อมกัน
```bash
./scripts/dev.sh
```
บริการที่เปิดขึ้นบน `127.0.0.1`:
- **Ezy-Rig v2 Thai Studio UI:** `http://127.0.0.1:5173`
- **FastAPI Backend API:** `http://127.0.0.1:8000`
- **OpenBone Web Editor:** `http://127.0.0.1:5174`

กด `Ctrl+C` เพื่อหยุดทุกบริการพร้อมกันอย่างสะอาด

## โครงสร้างสถาปัตยกรรม (Architecture)

- **`frontend/`** — React 19 + TypeScript + Vite + Tailwind CSS + Zustand (Dark-mode Thai Studio UI)
  - **AI คุมระบบ (Orchestrator):** แชตภาษาไทยแบบ multi-turn ผ่าน `agy` CLI พร้อม SSE streaming, tool status, และพรีวิวภาพ/GIF
  - **สไปรต์ชีต (sprite-gen):** ควบคุม `prepare` (`pixel_unfake`) → `gen-set` (`--provider antigravity`) → `extract` (`Decontam`) → `compose-atlas` → Curation Webview → ส่งออก Godot 4 `.tres`/`.tscn` ZIP
  - **ริก 2D โปร (OpenBone):** ฝัง OpenBone Web Editor คู่กับ MCP Power Panel (`new_project`, `import_image`/`process_image`, `auto_rig` + `Weighted Mesh` + `IK` + `Physics`, `render_frame`/`render_gif`, ส่งออก Godot 4 `.tres`/`.tscn` หรือ `.obone`/`.obonb`)
- **`backend/`** — FastAPI + `uv` จัดการ workspace (`workspace_data/`), SSE bridges (`sprite-gen`, `agy`), และ stdio JSON-RPC 2.0 client สำหรับ OpenBone MCP
- **`engines/open-bone/`** — Gitignored, ติดตั้งอัตโนมัติผ่าน `./scripts/setup.sh`

## การทดสอบ (Testing)

```bash
# Backend tests
cd backend && uv run pytest

# Frontend tests & production build
cd frontend && npm test -- --run && npm run build
```

## เครดิตและไลเซนส์ (Credits & Licenses)

ดูรายละเอียดการอ้างอิงลิขสิทธิ์ใน [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md):
- **UXCentury/open-bone** — MIT License
- **aldegad/sprite-gen** — Apache-2.0 License
