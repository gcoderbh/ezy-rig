from __future__ import annotations

import asyncio
import json
import os
import shutil
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse

from app.config import get_settings
from app.models import SpriteForgeStatus, SpriteForgeVideoRequest
from app.security import safe_resolve, sanitize_filename, validate_slug
from app.services.godot_spriteframes import export_godot_spriteframes_zip
from app.services.job_registry import JobRegistry
from app.services.project_store import ProjectStore
from app.services.sprite_forge_bridge import (
    ALLOWED_VIDEO_EXTS,
    build_finish_argv,
    build_matte_argv,
    build_package_argv,
    build_preview_sheet_and_gif,
    build_selection_argv,
    default_target_height,
    has_transparency,
    load_selected_frame_paths,
    locate_forge_scripts,
    missing_required_scripts,
    probe_sprite_forge,
    register_frames_foot_lock,
)

router = APIRouter(tags=["sprite-forge"])


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _store() -> ProjectStore:
    return ProjectStore(get_settings().workspace_root)


def _load_project(project_id: str) -> tuple[Any, Path]:
    try:
        validate_slug(project_id)
        store = _store()
        return store.get_project(project_id), store.project_dir(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/sprite-forge/doctor", response_model=SpriteForgeStatus)
async def sprite_forge_doctor() -> SpriteForgeStatus:
    return await probe_sprite_forge(get_settings())


@router.get("/api/projects/{project_id}/sprite-forge/clips")
async def list_clips(project_id: str) -> dict[str, Any]:
    _meta, proj_dir = _load_project(project_id)
    clips_dir = safe_resolve(proj_dir, "sprite_forge/clips")
    if not clips_dir.is_dir():
        return {"clips": []}
    items = []
    for p in sorted(clips_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in ALLOWED_VIDEO_EXTS:
            rel = f"sprite_forge/clips/{p.name}"
            items.append(
                {
                    "filename": p.name,
                    "rel_path": rel,
                    "url": f"/api/projects/{project_id}/files/{rel}",
                    "size_bytes": p.stat().st_size,
                }
            )
    return {"clips": items}


@router.post("/api/projects/{project_id}/sprite-forge/upload-clip")
async def upload_clip(
    project_id: str,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    _meta, proj_dir = _load_project(project_id)
    raw_name = file.filename or "clip.mp4"
    try:
        clean_name = sanitize_filename(raw_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported video format '{ext}'. Allowed: .mp4, .mov, .webm",
        )

    clips_dir = safe_resolve(proj_dir, "sprite_forge/clips")
    clips_dir.mkdir(parents=True, exist_ok=True)
    dest = safe_resolve(clips_dir, clean_name)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded clip is empty")
    dest.write_bytes(content)

    rel_path = f"sprite_forge/clips/{clean_name}"
    return {
        "filename": clean_name,
        "rel_path": rel_path,
        "url": f"/api/projects/{project_id}/files/{rel_path}",
        "size_bytes": len(content),
    }


async def _run_cli_stage(
    argv: list[str],
    *,
    cwd: Path,
    job_id: str,
    registry: JobRegistry,
    stage: str,
) -> tuple[int, list[str]]:
    env = {**os.environ, "PYTHONUTF8": "1"}
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=env,
    )
    registry.register(job_id, proc)
    lines: list[str] = []
    assert proc.stdout is not None
    while True:
        raw = await proc.stdout.readline()
        if not raw:
            break
        line = raw.decode("utf-8", errors="replace").rstrip()
        if line:
            lines.append(line)
    rc = await proc.wait()
    registry.unregister(job_id)
    return rc, lines


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


@router.post("/api/projects/{project_id}/sprite-forge/video-to-sprite/stream")
async def video_to_sprite_stream(
    project_id: str,
    payload: SpriteForgeVideoRequest,
    request: Request,
) -> StreamingResponse:
    meta, proj_dir = _load_project(project_id)
    settings = get_settings()
    scripts = locate_forge_scripts(settings.sprite_forge_dir)
    missing = missing_required_scripts(scripts)
    if missing:
        raise HTTPException(
            status_code=503,
            detail=f"agent-sprite-forge scripts missing: {missing[0]}",
        )

    try:
        clean_clip = sanitize_filename(payload.clip_filename)
        clip_path = safe_resolve(proj_dir, f"sprite_forge/clips/{clean_clip}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not clip_path.is_file():
        raise HTTPException(status_code=404, detail=f"Clip '{clean_clip}' not found")

    master_path: Path | None = None
    if payload.use_master_blueprint and meta.master_blueprint:
        try:
            candidate = safe_resolve(proj_dir, f"refs/{meta.master_blueprint}")
            if candidate.is_file():
                master_path = candidate
        except ValueError:
            master_path = None

    job_id = f"sf_{uuid.uuid4().hex[:10]}"
    registry: JobRegistry = request.app.state.job_registry
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_id = f"{ts}_{payload.action}_{payload.finish}_{uuid.uuid4().hex[:6]}"
    run_dir = safe_resolve(proj_dir, f"sprite_forge/runs/{run_id}")
    run_dir.mkdir(parents=True, exist_ok=True)
    target_h = default_target_height(payload.finish, payload.target_height)

    async def event_stream() -> AsyncIterator[str]:
        try:
            # Stage 1: Soft Matte
            matte_dir = run_dir / "01_matte"
            yield _sse("stage", {"stage": "matte", "label": "1/5 เจาะพื้นหลัง Soft Matte"})
            matte_argv = build_matte_argv(
                scripts,
                video_path=clip_path,
                output_dir=matte_dir,
                action=payload.action,
                fps=payload.fps,
                reference_path=master_path,
            )
            rc, lines = await _run_cli_stage(
                matte_argv, cwd=run_dir, job_id=job_id, registry=registry, stage="matte"
            )
            for line in lines[-6:]:
                yield _sse("log", {"stage": "matte", "line": line})
            if rc != 0:
                yield _sse(
                    "error", {"stage": "matte", "message": lines[-1] if lines else f"rc={rc}"}
                )
                return

            # Stage 2: Register / Lock Feet
            reg_dir = run_dir / "02_register"
            reg_frames_dir = reg_dir / "frames"
            yield _sse("stage", {"stage": "register", "label": "2/5 จัดตำแหน่งและล็อกระดับเท้า"})
            reg_info = register_frames_foot_lock(
                matte_dir / "frames-clean", reg_frames_dir, lock_feet=payload.lock_feet
            )
            yield _sse(
                "log",
                {
                    "stage": "register",
                    "line": (
                        f"Registered {reg_info['frames']} frames "
                        f"(lock_feet={payload.lock_feet}, max_shift_y={reg_info['max_shift_y']}px)"
                    ),
                },
            )

            # Stage 3: Gait Loop / Retime
            select_dir = run_dir / "03_select"
            yield _sse("stage", {"stage": "select", "label": "3/5 คัดเลือกเฟรมลูป / Retime"})
            sel_argv = build_selection_argv(
                scripts,
                frames_dir=reg_frames_dir,
                output_dir=select_dir,
                action=payload.action,
                fps=payload.fps,
                frame_count=int(reg_info["frames"]),
            )
            rc, lines = await _run_cli_stage(
                sel_argv, cwd=run_dir, job_id=job_id, registry=registry, stage="select"
            )
            for line in lines[-4:]:
                yield _sse("log", {"stage": "select", "line": line})
            if rc != 0:
                fallback_dir = run_dir / "03_select_retime"
                yield _sse("log", {"stage": "select", "line": "gait_loop fallback -> retime.py"})
                sel_argv = build_selection_argv(
                    scripts,
                    frames_dir=reg_frames_dir,
                    output_dir=fallback_dir,
                    action=payload.action,
                    fps=payload.fps,
                    frame_count=int(reg_info["frames"]),
                    force_retime=True,
                )
                rc, lines = await _run_cli_stage(
                    sel_argv, cwd=run_dir, job_id=job_id, registry=registry, stage="select"
                )
                for line in lines[-4:]:
                    yield _sse("log", {"stage": "select", "line": line})
                select_dir = fallback_dir
            selection_json = select_dir / "selection.json"

            # Stage 4: Finish (HD / Pixel / Hibit + OKLab Colour Lock)
            finish_dir = run_dir / "04_finish"
            yield _sse(
                "stage",
                {"stage": "finish", "label": f"4/5 เก็บงานภาพ ({payload.finish.upper()})"},
            )
            master_rgba = master_path if (master_path and has_transparency(master_path)) else None
            finish_argv = build_finish_argv(
                scripts,
                frames_dir=reg_frames_dir,
                output_dir=finish_dir,
                action=payload.action,
                finish=payload.finish,
                target_height=target_h,
                lock_feet=payload.lock_feet,
                colour_lock=payload.colour_lock,
                master_rgba_path=master_rgba,
            )
            rc, lines = await _run_cli_stage(
                finish_argv, cwd=run_dir, job_id=job_id, registry=registry, stage="finish"
            )
            for line in lines[-6:]:
                yield _sse("log", {"stage": "finish", "line": line})
            if rc not in (0, 4):
                yield _sse(
                    "error", {"stage": "finish", "message": lines[-1] if lines else f"rc={rc}"}
                )
                return

            finish_meta = _read_json_safe(finish_dir / "finish.json")
            size = finish_meta.get("size") or [target_h, target_h]
            anchor = finish_meta.get("anchor") or [int(size[0]) // 2, int(size[1]) - 1]

            # Stage 5: Package + Godot 4 ZIP + Preview
            pkg_dir = run_dir / "05_package"
            yield _sse("stage", {"stage": "package", "label": "5/5 แพ็กเกจ Sprite & ส่งออก Godot 4"})
            pkg_argv = build_package_argv(
                scripts,
                clean_dir=finish_dir / "frames",
                output_dir=pkg_dir,
                action=payload.action,
                finish=payload.finish,
                fps=payload.fps,
                source_size=(int(size[0]), int(size[1])),
                source_anchor=(int(anchor[0]), int(anchor[1])),
                selection_path=selection_json if selection_json.is_file() else None,
            )
            rc, lines = await _run_cli_stage(
                pkg_argv, cwd=run_dir, job_id=job_id, registry=registry, stage="package"
            )
            for line in lines[-4:]:
                yield _sse("log", {"stage": "package", "line": line})

            selected_frames = load_selected_frame_paths(
                finish_dir / "frames", selection_json if selection_json.is_file() else None
            )
            sheet_path = run_dir / "preview_sheet.png"
            gif_path = run_dir / "preview.gif"
            build_preview_sheet_and_gif(selected_frames, sheet_path, gif_path, payload.fps)

            # Build Godot 4 .tres/.tscn ZIP using existing godot_spriteframes service
            godot_stage_dir = run_dir / "godot_input"
            state_dir = godot_stage_dir / "frames" / payload.action
            state_dir.mkdir(parents=True, exist_ok=True)
            for idx, frame_path in enumerate(selected_frames):
                shutil.copy2(frame_path, state_dir / f"frame_{idx:04d}.png")

            export_rel = f"exports/sprite_forge_{payload.action}_{run_id}.zip"
            export_zip = safe_resolve(proj_dir, export_rel)
            godot_style = "pixel_art" if payload.finish in ("pixel", "hibit") else "ghibli_2d"
            export_godot_spriteframes_zip(
                run_dir=godot_stage_dir,
                out_zip=export_zip,
                character_id=f"{payload.action}_sprite",
                style=godot_style,
            )

            matte_report = _read_json_safe(matte_dir / "frames-clean" / "matte-report.json")
            run_rel_base = f"sprite_forge/runs/{run_id}"
            file_base = f"/api/projects/{project_id}/files"
            yield _sse(
                "result",
                {
                    "run_id": run_id,
                    "action": payload.action,
                    "finish": payload.finish,
                    "fps": payload.fps,
                    "frame_count": len(selected_frames),
                    "contact_sheet_url": f"{file_base}/{run_rel_base}/preview_sheet.png",
                    "preview_gif_url": f"{file_base}/{run_rel_base}/preview.gif",
                    "godot_zip_url": f"{file_base}/{export_rel}",
                    "godot_zip_rel_path": export_rel,
                    "qa": {
                        "matte": matte_report,
                        "finish": finish_meta.get("qa") or finish_meta,
                        "register": reg_info,
                    },
                },
            )
            yield _sse("done", {"run_id": run_id, "ok": True})
        except asyncio.CancelledError:
            yield _sse("cancelled", {"job_id": job_id})
        except Exception as exc:
            yield _sse("error", {"stage": "pipeline", "message": str(exc)})
        finally:
            registry.unregister(job_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"X-Job-Id": job_id, "Cache-Control": "no-cache"},
    )
