from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.config import get_settings
from app.models import ProjectCreate, ProjectMeta, RefItem
from app.security import safe_resolve
from app.services.project_store import ProjectStore

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _get_store() -> ProjectStore:
    return ProjectStore(get_settings().workspace_root)


@router.get("", response_model=list[ProjectMeta])
async def list_projects() -> list[ProjectMeta]:
    return _get_store().list_projects()


@router.post("", response_model=ProjectMeta, status_code=201)
async def create_project(payload: ProjectCreate) -> ProjectMeta:
    try:
        return _get_store().create_project(payload.name, payload.style)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}", response_model=ProjectMeta)
async def get_project(project_id: str) -> ProjectMeta:
    try:
        return _get_store().get_project(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{project_id}")
async def delete_project(project_id: str) -> dict[str, object]:
    try:
        deleted = _get_store().delete_project(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    return {"deleted": True, "id": project_id}


@router.get("/{project_id}/refs", response_model=list[RefItem])
async def list_refs(project_id: str) -> list[RefItem]:
    try:
        return _get_store().list_refs(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project_id}/refs", response_model=RefItem, status_code=201)
async def upload_ref(
    project_id: str,
    file: UploadFile = File(...),
    is_master_blueprint: bool = Form(False),
) -> RefItem:
    content = await file.read()
    filename = file.filename or "reference.png"
    try:
        return _get_store().save_ref(
            project_id=project_id,
            filename=filename,
            content=content,
            is_master_blueprint=is_master_blueprint,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{project_id}/refs/{filename}")
async def delete_ref(project_id: str, filename: str) -> dict[str, object]:
    try:
        deleted = _get_store().delete_ref(project_id, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Reference '{filename}' not found")
    return {"deleted": True, "filename": filename}


@router.get("/{project_id}/files/{rel_path:path}")
async def get_project_file(project_id: str, rel_path: str) -> FileResponse:
    store = _get_store()
    try:
        proj_dir = store.project_dir(project_id)
        if not (proj_dir / "project.json").is_file():
            raise FileNotFoundError(f"Project '{project_id}' not found")
        target = safe_resolve(proj_dir, rel_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"File '{rel_path}' not found")
    return FileResponse(target)
