# Ezy-Rig v2 — สตูดิโอแอนิเมชัน 2D ภาษาไทย (Thai-Primary Studio Orchestrator)

Ezy-Rig v2 คือสตูดิโอแอนิเมชัน 2D แบบ localhost-first ที่รวมเอนจินโอเพนซอร์ส 2 ตัวไว้ใต้หน้าจอภาษาไทยและ AI Orchestrator (`agy`) เดียวกัน เพื่อสร้างสไปรต์ชีต ริก 2D ระดับโปร และส่งออกสู่ **Godot 4 (`.tres`/`.tscn`)** ได้ทันที

> **English Summary:** Ezy-Rig v2 is a localhost-first Thai-primary 2D animation studio orchestrator unifying **UXCentury/open-bone** (2D skeletal rigging, Weighted Mesh, IK, Physics, State Machine, 155-tool MCP server), **aldegad/sprite-gen** (AI spritesheet pipeline with `pixel_unfake` & `Decontam`), and **`agy` CLI** multi-turn orchestration.

---

## Character Showcase Gallery (24 FPS Live Preview)

All 4 characters below were rigged, weighted, animated at **24 FPS**, and visually verified end-to-end in Ezy-Rig v2 + OpenBone using our battle-tested **[2D Rigging & Animation Playbook](docs/2d-rigging-playbook.md)** (Zero-Drift Leg IK `0.0px`, Weighted-Mesh Physics Constraints, Zero-Jitter Eye Blinking, 2.5D Contra-Rotation Twist, and Godot 4 `.obone` / `.obonb` / `.tres` / `.tscn` export).

### 1. Chibi Fluffy Mouse *(Flagship v9)*

| Run (24 FPS) | Idle (24 FPS) |
| :---: | :---: |
| <img src="showcase/chibi-fluffy-mouse/run_24fps.gif" width="260" alt="Chibi Fluffy Mouse Run 24 FPS" /> | <img src="showcase/chibi-fluffy-mouse/idle_24fps.gif" width="260" alt="Chibi Fluffy Mouse Idle 24 FPS" /> |

- **Highlights:** 2.5D Weighted-Mesh Contra-Rotation Twist, Tucked Paws, Symmetric Leg Crossover, Zero-Drift Leg IK (`0.0px`), Zero-Jitter Eye Blinking (`open -> half -> closed -> half -> open`), Physics Tail & Ears.
- **Rig & Proofs:** [`mouse.obone`](showcase/chibi-fluffy-mouse/mouse.obone) · [`mouse.obonb`](showcase/chibi-fluffy-mouse/mouse.obonb) · [Setup Bones](showcase/chibi-fluffy-mouse/setup_bones.png) · [Crossover Proof](showcase/chibi-fluffy-mouse/crossover_proof.png) · [Blink Closeup](showcase/chibi-fluffy-mouse/blink_closeup.png)

### 2. Fire Rooster Brawler

| Run (24 FPS) | Idle (24 FPS) |
| :---: | :---: |
| <img src="showcase/fire-rooster-brawler/run_24fps.gif" width="260" alt="Fire Rooster Brawler Run 24 FPS" /> | <img src="showcase/fire-rooster-brawler/idle_24fps.gif" width="260" alt="Fire Rooster Brawler Idle 24 FPS" /> |

- **Highlights:** Weighted-Mesh Ember Tail & Scarf Physics Constraints, Zero-Jitter Eye-Region Composite Blinking (`0px` diff outside eye box), Zero-Drift Leg IK (`0.0px`), Athletic Airborne Flight Run.
- **Rig & Proofs:** [`rooster.obone`](showcase/fire-rooster-brawler/rooster.obone) · [`rooster.obonb`](showcase/fire-rooster-brawler/rooster.obonb) · [Setup Bones](showcase/fire-rooster-brawler/setup_bones.png) · [Blink Closeup](showcase/fire-rooster-brawler/blink_closeup.png)

### 3. Werewolf Warrior *(Complete 9-Action 24 FPS Combat Pack)*

| Idle (24 FPS) | Walk (24 FPS) | Run (24 FPS) |
| :---: | :---: | :---: |
| <img src="showcase/werewolf-warrior/idle_24fps.gif" width="240" alt="Werewolf Warrior Idle 24 FPS" /> | <img src="showcase/werewolf-warrior/walk_24fps.gif" width="240" alt="Werewolf Warrior Walk 24 FPS" /> | <img src="showcase/werewolf-warrior/run_24fps.gif" width="240" alt="Werewolf Warrior Run 24 FPS" /> |

| Jump (24 FPS) | Slide (24 FPS) | 3-Hit Combo (24 FPS) | Death (24 FPS) |
| :---: | :---: | :---: | :---: |
| <img src="showcase/werewolf-warrior/jump_24fps.gif" width="180" alt="Werewolf Warrior Jump 24 FPS" /> | <img src="showcase/werewolf-warrior/slide_24fps.gif" width="180" alt="Werewolf Warrior Slide 24 FPS" /> | <img src="showcase/werewolf-warrior/combo_123_24fps.gif" width="180" alt="Werewolf Warrior 3-Hit Combo 24 FPS" /> | <img src="showcase/werewolf-warrior/death_24fps.gif" width="180" alt="Werewolf Warrior Death 24 FPS" /> |

- **Highlights:** Full 9-Action 24 FPS Combat Pack (`idle`, `walk`, `run`, `jump`, `slide`, `combo_123`, `death` + transitions), OpenBone State Machine, Zero-Drift Leg IK (`0.0px`), Godot 4 `.tres`/`.tscn` export ready.
- **Rig Files:** [`werewolf.obone`](showcase/werewolf-warrior/werewolf.obone) · [`werewolf.obonb`](showcase/werewolf-warrior/werewolf.obonb)

### 4. Chibi Snow Leopard *(v3 — Seamless Rasterizer + Godot 4 Spritesheet)*

| Run (24 FPS) | Idle (24 FPS) | Blink (24 FPS) |
| :---: | :---: | :---: |
| <img src="showcase/chibi-snow-leopard-v3/run_24fps.gif" width="240" alt="Chibi Snow Leopard v3 Run 24 FPS" /> | <img src="showcase/chibi-snow-leopard-v3/idle_24fps.gif" width="240" alt="Chibi Snow Leopard v3 Idle 24 FPS" /> | <img src="showcase/chibi-snow-leopard-v3/blink_24fps.gif" width="240" alt="Chibi Snow Leopard v3 Blink 24 FPS" /> |

- **Highlights:** Single-pass top-left-rule premultiplied-alpha bilinear mesh rasterizer (`patches/open-bone/0001-render-canvas-seamless-rasterizer.patch`, zero triangle seams), Zero-Drift 2-Bone Leg IK (`0.0px`), Weighted-Mesh Cape/Tail/Ears, Zero-Jitter Eye Blinking, and Godot 4 `.tres`/`.tscn` spritesheet export (74 frames across `idle`, `run`, `blink`).
- **Rig, Export & Proofs:** [`leopard_v3.obone`](showcase/chibi-snow-leopard-v3/leopard_v3.obone) · [`leopard_v3.obonb`](showcase/chibi-snow-leopard-v3/leopard_v3.obonb) · [`leopard_v3_godot_spritesheet_05x.zip`](showcase/chibi-snow-leopard-v3/leopard_v3_godot_spritesheet_05x.zip) · [Setup Bones](showcase/chibi-snow-leopard-v3/setup_bones.png) · [Rest Overlay](showcase/chibi-snow-leopard-v3/rest_overlay.png) · [Pipeline Scripts](scripts/leopard_v3/README.md)
- **Full 1x Spritesheet ZIP:** `leopard_v3_godot_spritesheet.zip` (~102 MB) exceeds GitHub's 100 MB per-file limit and is omitted from git. Regenerate it locally after `./scripts/setup.sh` with:
  ```bash
  cd backend && uv run python ../scripts/leopard_v3/leopard_v3_step5_export.py \
    --obone ../showcase/chibi-snow-leopard-v3/leopard_v3.obone \
    --out-dir ../workspace_data/exports/leopard_v3
  ```

---

## 2D Rigging & Animation Playbook

Read our production-tested **[`docs/2d-rigging-playbook.md`](docs/2d-rigging-playbook.md)** covering:
- Reference-locked modular art generation & `0.000%` magenta-halo `decontam`
- True side-3/4 facing angles, concentric knee/elbow engineering, and near/far depth shading
- Zero-Drift Gait IK (`max_foot_drift_px = 0.0`, `ik_clamps = 0`) at silky 24 FPS
- Zero-Jitter Eye-Region Composite Blinking & 2.5D Weighted-Mesh Contra-Rotation Twist
- Automated visual self-audit checklist before every export

---

## เริ่มต้นใช้งานอย่างรวดเร็ว (Quickstart)

### 1. ติดตั้งเอนจินและ Dependencies (ครั้งแรก)
```bash
./scripts/setup.sh
```
สคริปต์นี้จะโคลน `UXCentury/open-bone` (pinned SHA) ลงใน `engines/open-bone`, ใช้แพตช์จาก `patches/open-bone/` อัตโนมัติ, ซิงค์ Python dependencies ใน `backend/` ด้วย `uv`, และติดตั้ง npm packages ใน `frontend/`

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
- **`showcase/`** — แกลเลอรีตัวละคร 24 FPS พร้อมไฟล์ริก `.obone`/`.obonb` และภาพพิสูจน์คุณภาพสำหรับทั้ง 4 ตัวละคร
- **`patches/open-bone/`** — แพตช์ท้องถิ่นสำหรับ `UXCentury/open-bone` (เช่น seamless single-pass premultiplied-alpha bilinear mesh rasterizer) ที่ `./scripts/setup.sh` ใช้งานให้อัตโนมัติ
- **`scripts/leopard_v3/`** — สคริปต์ไปป์ไลน์สร้างริก แอนิเมชัน ตรวจสอบ และส่งออก Chibi Snow Leopard v3 (`.obone`/`.obonb`/Godot 4 spritesheet)
- **`docs/2d-rigging-playbook.md`** — คู่มือและเช็กลิสต์มาตรฐานการริกและทำแอนิเมชัน 2D ระดับโปร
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
