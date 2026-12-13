from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.models import ProjectMeta, RefItem
from app.security import safe_resolve
from app.services.agy_orchestrator import (
    build_agy_command,
    build_orchestrator_prompt,
    stream_agy_chat,
)
from app.services.job_registry import JobRegistry
from app.services.project_store import ProjectStore

router = APIRouter(prefix="/api/projects/{project_id}/orchestrator", tags=["orchestrator"])


class OrchestratorChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=20000)
    model: str | None = None
    resume_id: str | None = None
    attached_refs: list[str] = Field(default_factory=list)


def _load_project_context(project_id: str) -> tuple[ProjectMeta, Path, list[RefItem]]:
    settings = get_settings()
    store = ProjectStore(settings.workspace_root)
    try:
        meta = store.get_project(project_id)
        proj_dir = store.project_dir(project_id)
        refs = store.list_refs(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return meta, proj_dir, refs


@router.post("/chat")
async def orchestrator_chat(
    project_id: str,
    payload: OrchestratorChatRequest,
    request: Request,
) -> StreamingResponse:
    settings = get_settings()
    meta, proj_dir, refs = _load_project_context(project_id)

    validated_refs: list[str] = []
    for ref in payload.attached_refs:
        try:
            resolved = safe_resolve(proj_dir, ref)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        validated_refs.append(resolved.relative_to(proj_dir.resolve()).as_posix())

    prompt = build_orchestrator_prompt(
        project_meta=meta,
        project_dir=proj_dir,
        refs=refs,
        user_message=payload.message,
        attached_refs=validated_refs,
    )

    model = payload.model or settings.agy_default_model
    try:
        cmd = build_agy_command(
            agy_bin=settings.agy_bin,
            model=model,
            project_dir=proj_dir,
            prompt=prompt,
            resume_id=payload.resume_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    registry: JobRegistry = request.app.state.job_registry
    job_id = f"agy-{uuid.uuid4().hex[:10]}"

    return StreamingResponse(
        stream_agy_chat(
            project_id=project_id,
            project_dir=proj_dir,
            cmd=cmd,
            job_id=job_id,
            registry=registry,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Job-Id": job_id,
        },
    )
