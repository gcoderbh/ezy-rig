from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.models import ProjectMeta, ProjectStyle, RefItem
from app.security import assert_within, safe_resolve, sanitize_filename, validate_slug

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _generate_project_id(name: str) -> str:
    slug = _NON_ALNUM_RE.sub("-", name.lower()).strip("-")[:32]
    suffix = uuid.uuid4().hex[:6]
    candidate = f"{slug}-{suffix}" if slug else f"project-{suffix}"
    return validate_slug(candidate)


class ProjectStore:
    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()
        self.projects_root = (self.workspace_root / "projects").resolve()
        self.projects_root.mkdir(parents=True, exist_ok=True)

    def project_dir(self, project_id: str) -> Path:
        validate_slug(project_id)
        return assert_within(self.projects_root, self.projects_root / project_id)

    def _meta_path(self, project_id: str) -> Path:
        return safe_resolve(self.project_dir(project_id), "project.json")

    def _write_meta(self, meta: ProjectMeta) -> None:
        meta_path = self._meta_path(meta.id)
        meta_path.write_text(
            json.dumps(meta.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def list_projects(self) -> list[ProjectMeta]:
        projects: list[ProjectMeta] = []
        if not self.projects_root.exists():
            return projects
        for child in sorted(self.projects_root.iterdir()):
            meta_file = child / "project.json"
            if child.is_dir() and meta_file.is_file():
                try:
                    data = json.loads(meta_file.read_text(encoding="utf-8"))
                    projects.append(ProjectMeta.model_validate(data))
                except (json.JSONDecodeError, ValueError):
                    continue
        projects.sort(key=lambda p: p.created_at, reverse=True)
        return projects

    def create_project(self, name: str, style: ProjectStyle) -> ProjectMeta:
        project_id = _generate_project_id(name)
        proj_dir = self.project_dir(project_id)
        for sub in ("refs", "spritegen", "openbone", "exports"):
            (proj_dir / sub).mkdir(parents=True, exist_ok=True)
        meta = ProjectMeta(
            id=project_id,
            name=name.strip(),
            style=style,
            created_at=datetime.now(timezone.utc).isoformat(),
            master_blueprint=None,
        )
        self._write_meta(meta)
        return meta

    def get_project(self, project_id: str) -> ProjectMeta:
        meta_path = self._meta_path(project_id)
        if not meta_path.is_file():
            raise FileNotFoundError(f"Project '{project_id}' not found")
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return ProjectMeta.model_validate(data)

    def delete_project(self, project_id: str) -> bool:
        proj_dir = self.project_dir(project_id)
        if not proj_dir.exists():
            return False
        shutil.rmtree(proj_dir)
        return True

    def list_refs(self, project_id: str) -> list[RefItem]:
        meta = self.get_project(project_id)
        refs_dir = safe_resolve(self.project_dir(project_id), "refs")
        if not refs_dir.is_dir():
            return []
        items: list[RefItem] = []
        for entry in sorted(refs_dir.iterdir()):
            if entry.is_file():
                rel_path = f"refs/{entry.name}"
                items.append(
                    RefItem(
                        filename=entry.name,
                        rel_path=rel_path,
                        url=f"/api/projects/{project_id}/files/{rel_path}",
                        size_bytes=entry.stat().st_size,
                        is_master_blueprint=(meta.master_blueprint == rel_path),
                    )
                )
        return items

    def save_ref(
        self,
        project_id: str,
        filename: str,
        content: bytes,
        is_master_blueprint: bool = False,
    ) -> RefItem:
        meta = self.get_project(project_id)
        safe_name = sanitize_filename(filename)
        rel_path = f"refs/{safe_name}"
        dest = safe_resolve(self.project_dir(project_id), rel_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)

        if is_master_blueprint:
            meta = meta.model_copy(update={"master_blueprint": rel_path})
            self._write_meta(meta)

        return RefItem(
            filename=safe_name,
            rel_path=rel_path,
            url=f"/api/projects/{project_id}/files/{rel_path}",
            size_bytes=len(content),
            is_master_blueprint=(meta.master_blueprint == rel_path),
        )

    def delete_ref(self, project_id: str, filename: str) -> bool:
        meta = self.get_project(project_id)
        safe_name = sanitize_filename(filename)
        rel_path = f"refs/{safe_name}"
        target = safe_resolve(self.project_dir(project_id), rel_path)
        if not target.is_file():
            return False
        target.unlink()
        if meta.master_blueprint == rel_path:
            meta = meta.model_copy(update={"master_blueprint": None})
            self._write_meta(meta)
        return True
