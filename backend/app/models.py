from __future__ import annotations

from typing import Any, Literal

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


class OpenBoneNewRequest(BaseModel):
    name: str | None = None
    filename: str = "character.obone"
    width: int = Field(default=800, gt=0)
    height: int = Field(default=600, gt=0)
    overwrite: bool = True
    use_bridge: bool = False


class OpenBoneAutoRigRequest(BaseModel):
    filename: str = "character.obone"
    slots: list[str] | None = None
    ik: bool = True
    details: Literal["share", "bones"] = "share"
    root: str | None = None
    dry_run: bool = False
    trace_mesh: bool = False
    trace_max_hull: int = Field(default=48, ge=3, le=200)
    trace_interior: int = Field(default=4, ge=0, le=32)
    auto_weights: bool = False
    physics: bool = False
    physics_bones: list[str] | None = None
    ik_constraints: list[dict[str, Any]] | None = None
    use_bridge: bool = False


class OpenBoneRenderRequest(BaseModel):
    mode: Literal["frame", "gif"] = "frame"
    filename: str = "character.obone"
    animation: str | None = None
    time: float | None = None
    state_machine: str | None = None
    skin: str | None = None
    duration: float = Field(default=2.0, gt=0, le=20)
    fps: int = Field(default=20, ge=1, le=60)
    scale: float = Field(default=1.0, gt=0, le=4)
    show_bones: bool | None = None
    wireframe: bool = False
    use_bridge: bool = False


class OpenBoneExportGodotRequest(BaseModel):
    mode: Literal["spritesheet", "obone", "obonb"] = "spritesheet"
    filename: str = "character.obone"
    out_name: str | None = None
    animation: str | None = None
    animations: list[str] | None = None
    fps: int = Field(default=30, ge=1, le=60)
    scale: float = Field(default=1.0, gt=0, le=4)
    transparent: bool = True
    embed: bool = True
    pack: bool = True
    use_bridge: bool = False


class OpenBoneCallToolRequest(BaseModel):
    tool: str = Field(..., min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    filename: str = "character.obone"
    use_bridge: bool = False
