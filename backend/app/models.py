from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ProjectStyle = Literal["pixel_art", "ghibli_2d"]


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    style: ProjectStyle = "pixel_art"


class ProjectMeta(BaseModel):
    id: str
    name: str
    style: ProjectStyle
    created_at: str
    master_blueprint: str | None = None


class RefItem(BaseModel):
    filename: str
    rel_path: str
    url: str
    size_bytes: int
    is_master_blueprint: bool


class AgyStatus(BaseModel):
    available: bool
    binary_path: str
    version: str | None = None
    error: str | None = None


class SpriteGenStatus(BaseModel):
    available: bool
    command: str | None = None
    version: str | None = None
    error: str | None = None


class OpenBoneMcpStatus(BaseModel):
    available: bool
    tool_count: int = 0
    server_version: str | None = None
    error: str | None = None


class OpenBoneEditorStatus(BaseModel):
    available: bool
    url: str
    status_code: int | None = None
    error: str | None = None


class EngineStatusResponse(BaseModel):
    agy: AgyStatus
    sprite_gen: SpriteGenStatus
    openbone_mcp: OpenBoneMcpStatus
    openbone_editor: OpenBoneEditorStatus
