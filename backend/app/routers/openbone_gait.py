from __future__ import annotations

import io
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from PIL import Image

from app.config import get_settings
from app.models import OpenBoneGaitRequest
from app.security import safe_resolve, sanitize_filename, validate_slug
from app.services.openbone_gait import (
    generate_zero_drift_gait,
    upsert_animation_in_doc,
)
from app.services.openbone_gait_render import (
    compose_gait_gif,
    compose_gait_sheet,
    render_travel_verification_strip,
)
from app.services.openbone_mcp import OpenBoneMcpClient, OpenBoneMcpError, extract_image_bytes
from app.services.project_store import ProjectStore

router = APIRouter(tags=["openbone-gait"])


def _load_project(project_id: str) -> tuple[Any, Path]:
    try:
        validate_slug(project_id)
        store = ProjectStore(get_settings().workspace_root)
        return store.get_project(project_id), store.project_dir(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _resolve_obone_path(proj_dir: Path, filename: str) -> tuple[Path, str]:
    clean_name = sanitize_filename(filename)
    if not clean_name.endswith(".obone"):
        clean_name = f"{clean_name}.obone"
    rel_path = f"openbone/{clean_name}"
    return safe_resolve(proj_dir, rel_path), rel_path


@router.post("/api/projects/{project_id}/openbone/apply-gait")
async def openbone_apply_gait(
    project_id: str,
    payload: OpenBoneGaitRequest,
) -> dict[str, Any]:
    _meta, proj_dir = _load_project(project_id)
    try:
        obone_path, obone_rel = _resolve_obone_path(proj_dir, payload.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not obone_path.is_file():
        raise HTTPException(status_code=404, detail=f"OpenBone file '{obone_rel}' not found")

    try:
        doc = json.loads(obone_path.read_text(encoding="utf-8"))
        gait = generate_zero_drift_gait(doc, payload)
        upsert_animation_in_doc(doc, gait.animation)
        obone_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_dir_rel = f"renders/gait_{gait.report.animation_name}_{ts}"
    out_dir = safe_resolve(proj_dir, out_dir_rel)
    out_dir.mkdir(parents=True, exist_ok=True)

    frames: list[Image.Image] = []
    times: list[float] = []
    try:
        async with OpenBoneMcpClient(
            settings=get_settings(),
            project_path=obone_path,
            use_bridge=payload.use_bridge,
            timeout=120.0,
        ) as client:
            for idx in range(gait.report.frames):
                t = idx * gait.report.duration / float(gait.report.frames)
                times.append(t)
                res = await client.call_tool(
                    "render_frame",
                    {
                        "animation": gait.report.animation_name,
                        "time": t,
                        "scale": 0.65,
                        "showBones": False,
                    },
                )
                extracted = extract_image_bytes(res)
                if extracted is None:
                    raise OpenBoneMcpError(f"render_frame returned no image for frame {idx}")
                frames.append(Image.open(io.BytesIO(extracted[0])).convert("RGBA"))
    except OpenBoneMcpError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    sheet_rel = f"{out_dir_rel}/{gait.report.animation_name}_sheet.png"
    travel_rel = f"{out_dir_rel}/travel.png"
    gif_rel = f"{out_dir_rel}/{gait.report.animation_name}.gif"

    compose_gait_sheet(frames, times, safe_resolve(proj_dir, sheet_rel))
    compose_gait_gif(frames, gait.report.fps, safe_resolve(proj_dir, gif_rel))
    render_travel_verification_strip(
        frames,
        stride_px=gait.report.stride_world_units,
        planted_per_frame=gait.planted_per_frame,
        ankle_xy_per_frame=gait.ankle_world_xy_per_frame,
        doc_width=float(doc.get("width", 800)),
        doc_height=float(doc.get("height", 600)),
        origin_x=float(doc.get("originX", 400)),
        origin_y=float(doc.get("originY", 50)),
        out_path=safe_resolve(proj_dir, travel_rel),
    )

    return {
        "ok": True,
        "obone_rel_path": obone_rel,
        "sheet_url": f"/api/projects/{project_id}/files/{sheet_rel}",
        "travel_url": f"/api/projects/{project_id}/files/{travel_rel}",
        "gif_url": f"/api/projects/{project_id}/files/{gif_rel}",
        "gait_report": asdict(gait.report),
    }
