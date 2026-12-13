from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.models import ProjectMeta, ProjectStyle
from app.security import assert_within, safe_resolve, validate_slug
from app.services.godot_spriteframes import export_godot_spriteframes_zip
from app.services.job_registry import JobRegistry
from app.services.project_store import ProjectStore
from app.services.spritegen_bridge import (
    CurationServerManager,
    build_spritegen_args,
    stream_spritegen_command,
)

router = APIRouter(prefix="/api/projects/{project_id}/spritegen", tags=["spritegen"])


class PrepareRequest(BaseModel):
    run_name: str = Field(..., min_length=1, max_length=64)
    character_id: str = Field(..., min_length=1, max_length=64)
    base_image: str | None = None
    cell_size: int | None = None
    style: str | None = None
    description: str | None = None
    fit_pixel_unfake: bool | None = None
    force: bool = False


class GenRequest(BaseModel):
    mode: Literal["gen-set", "gen"] = "gen-set"
    run_name: str | None = None
    provider: str = "antigravity"
    states: str | None = None
    model: str | None = None
    concurrency: int | None = None
    force: bool = False
    prompt: str | None = None
    out_rel: str | None = None
    refs: list[str] = Field(default_factory=list)
    aspect_ratio: str | None = None
    transparent: bool = False


class ExtractRequest(BaseModel):
    run_name: str = Field(..., min_length=1, max_length=64)
    states: str | None = None
    decontam: Literal["off", "auto", "palette"] | None = None
    segmentation: Literal["components", "projection"] | None = None
    allow_slot_fallback: bool = False


class ComposeAtlasRequest(BaseModel):
    run_name: str = Field(..., min_length=1, max_length=64)


class CurationStartRequest(BaseModel):
    run_name: str = Field(..., min_length=1, max_length=64)


class ExportGodotRequest(BaseModel):
    run_name: str = Field(..., min_length=1, max_length=64)
    character_id: str | None = None
    res_mount: str = "res://assets/sprites"
    style: ProjectStyle | None = None


def _get_store() -> ProjectStore:
    return ProjectStore(get_settings().workspace_root)


def _load_project(project_id: str) -> tuple[ProjectMeta, Path]:
    store = _get_store()
    try:
        meta = store.get_project(project_id)
        proj_dir = store.project_dir(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return meta, proj_dir


def _sse_response(
    request: Request,
    args: list[str],
    cwd: Path,
) -> StreamingResponse:
    registry: JobRegistry = request.app.state.job_registry
    job_id = f"sg-{uuid.uuid4().hex[:10]}"
    return StreamingResponse(
        stream_spritegen_command(args=args, cwd=cwd, job_id=job_id, registry=registry),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Job-Id": job_id,
        },
    )


@router.post("/prepare")
async def spritegen_prepare(
    project_id: str,
    payload: PrepareRequest,
    request: Request,
) -> StreamingResponse:
    meta, proj_dir = _load_project(project_id)
    base_image = payload.base_image or meta.master_blueprint
    fit_pixel_unfake = payload.fit_pixel_unfake
    if fit_pixel_unfake is None:
        fit_pixel_unfake = meta.style == "pixel_art"
    try:
        args = build_spritegen_args(
            "prepare",
            project_dir=proj_dir,
            run_name=payload.run_name,
            character_id=payload.character_id,
            base_image=base_image,
            cell_size=payload.cell_size,
            style=payload.style or meta.style,
            description=payload.description,
            fit_pixel_unfake=fit_pixel_unfake,
            force=payload.force,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _sse_response(request, args, proj_dir)


@router.post("/gen")
async def spritegen_gen(
    project_id: str,
    payload: GenRequest,
    request: Request,
) -> StreamingResponse:
    _, proj_dir = _load_project(project_id)
    try:
        args = build_spritegen_args(
            payload.mode,
            project_dir=proj_dir,
            run_name=payload.run_name,
            provider=payload.provider,
            states=payload.states,
            model=payload.model,
            concurrency=payload.concurrency,
            force=payload.force,
            prompt=payload.prompt,
            out_rel=payload.out_rel,
            refs=payload.refs,
            aspect_ratio=payload.aspect_ratio,
            transparent=payload.transparent,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _sse_response(request, args, proj_dir)


@router.post("/extract")
async def spritegen_extract(
    project_id: str,
    payload: ExtractRequest,
    request: Request,
) -> StreamingResponse:
    _, proj_dir = _load_project(project_id)
    try:
        args = build_spritegen_args(
            "extract",
            project_dir=proj_dir,
            run_name=payload.run_name,
            states=payload.states,
            decontam=payload.decontam,
            segmentation=payload.segmentation,
            allow_slot_fallback=payload.allow_slot_fallback,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _sse_response(request, args, proj_dir)


@router.post("/compose-atlas")
async def spritegen_compose_atlas(
    project_id: str,
    payload: ComposeAtlasRequest,
    request: Request,
) -> StreamingResponse:
    _, proj_dir = _load_project(project_id)
    try:
        args = build_spritegen_args(
            "compose-atlas",
            project_dir=proj_dir,
            run_name=payload.run_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _sse_response(request, args, proj_dir)


@router.get("/runs")
async def list_runs(project_id: str) -> dict[str, Any]:
    _, proj_dir = _load_project(project_id)
    sg_root = assert_within(proj_dir, proj_dir / "spritegen")
    if not sg_root.is_dir():
        return {"runs": []}
    runs: list[dict[str, Any]] = []
    for entry in sorted(sg_root.iterdir()):
        if not entry.is_dir():
            continue
        has_atlas = (entry / "sprite-sheet-alpha.png").is_file()
        has_manifest = (entry / "manifest.json").is_file()
        runs.append(
            {
                "run_name": entry.name,
                "has_atlas": has_atlas,
                "has_manifest": has_manifest,
                "atlas_url": (
                    f"/api/projects/{project_id}/files/spritegen/{entry.name}/sprite-sheet-alpha.png"
                    if has_atlas
                    else None
                ),
            }
        )
    return {"runs": runs}


@router.get("/runs/{run_name}/frames")
async def list_run_frames(project_id: str, run_name: str) -> dict[str, Any]:
    _, proj_dir = _load_project(project_id)
    try:
        validate_slug(run_name)
        run_dir = safe_resolve(proj_dir / "spritegen", run_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not run_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Run '{run_name}' not found")

    atlas_file = run_dir / "sprite-sheet-alpha.png"
    atlas_url = (
        f"/api/projects/{project_id}/files/spritegen/{run_name}/sprite-sheet-alpha.png"
        if atlas_file.is_file()
        else None
    )

    frames_by_state: dict[str, list[dict[str, Any]]] = {}
    frames_root = run_dir / "frames"
    if frames_root.is_dir():
        for state_dir in sorted(p for p in frames_root.iterdir() if p.is_dir()):
            pngs = sorted(state_dir.glob("*.png"))
            if not pngs:
                continue
            frames_by_state[state_dir.name] = [
                {
                    "filename": png.name,
                    "rel_path": f"spritegen/{run_name}/frames/{state_dir.name}/{png.name}",
                    "url": (
                        f"/api/projects/{project_id}/files/"
                        f"spritegen/{run_name}/frames/{state_dir.name}/{png.name}"
                    ),
                }
                for png in pngs
            ]

    return {
        "run_name": run_name,
        "atlas_url": atlas_url,
        "has_manifest": (run_dir / "manifest.json").is_file(),
        "states": frames_by_state,
    }


@router.post("/curation/start")
async def start_curation(
    project_id: str,
    payload: CurationStartRequest,
    request: Request,
) -> dict[str, Any]:
    _, proj_dir = _load_project(project_id)
    try:
        validate_slug(payload.run_name)
        run_dir = safe_resolve(proj_dir / "spritegen", payload.run_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not run_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Run '{payload.run_name}' not found")

    manager: CurationServerManager = request.app.state.curation_manager
    return manager.start(project_id, run_dir)


@router.post("/curation/stop")
async def stop_curation(project_id: str, request: Request) -> dict[str, Any]:
    _load_project(project_id)
    manager: CurationServerManager = request.app.state.curation_manager
    return manager.stop(project_id)


@router.get("/curation/status")
async def curation_status(project_id: str, request: Request) -> dict[str, Any]:
    _load_project(project_id)
    manager: CurationServerManager = request.app.state.curation_manager
    return manager.status(project_id)


@router.post("/export-godot")
async def export_godot(
    project_id: str,
    payload: ExportGodotRequest,
) -> dict[str, Any]:
    meta, proj_dir = _load_project(project_id)
    char_id = payload.character_id or payload.run_name
    style = payload.style or meta.style
    try:
        validate_slug(payload.run_name)
        validate_slug(char_id)
        run_dir = safe_resolve(proj_dir / "spritegen", payload.run_name)
        exports_dir = assert_within(proj_dir, proj_dir / "exports")
        exports_dir.mkdir(parents=True, exist_ok=True)
        zip_name = f"{char_id}_{payload.run_name}_godot4.zip"
        out_zip = safe_resolve(exports_dir, zip_name)
        result = export_godot_spriteframes_zip(
            run_dir=run_dir,
            out_zip=out_zip,
            character_id=char_id,
            style=style,
            res_mount=payload.res_mount,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        **result,
        "download_url": f"/api/projects/{project_id}/files/exports/{zip_name}",
    }
