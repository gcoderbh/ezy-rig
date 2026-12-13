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


class SpriteForgeStatus(BaseModel):
    available: bool
    skills_dir: str
    skills_count: int = 0
    overall: str | None = None
    ffmpeg_ok: bool = False
    numpy_ok: bool = False
    scipy_ok: bool = False
    video_api_routes: dict[str, bool] = Field(
        default_factory=lambda: {"xai": False, "fal": False, "byteplus": False}
    )
    clip_upload_ready: bool = False
    error: str | None = None


class EngineStatusResponse(BaseModel):
    agy: AgyStatus
    sprite_gen: SpriteGenStatus
    openbone_mcp: OpenBoneMcpStatus
    openbone_editor: OpenBoneEditorStatus
    sprite_forge: SpriteForgeStatus


SpriteForgeAction = Literal["idle", "walk", "run", "attack", "jump", "hurt"]
SpriteForgeFinish = Literal["hd", "pixel", "hibit"]


class SpriteForgeVideoRequest(BaseModel):
    clip_filename: str = Field(..., min_length=1, max_length=200)
    action: SpriteForgeAction = "run"
    finish: SpriteForgeFinish = "hd"
    target_height: int | None = Field(default=None, ge=16, le=1024)
    fps: int = Field(default=12, ge=1, le=60)
    colour_lock: bool = True
    lock_feet: bool = True
    use_master_blueprint: bool = True


class OpenBoneGaitRequest(BaseModel):
    filename: str = "character.obone"
    mode: Literal["run", "walk"] = "run"
    animation_name: str | None = None
    frames: int | None = Field(default=None, ge=4, le=48)
    fps: int | None = Field(default=None, ge=4, le=60)
    duration: float | None = Field(default=None, gt=0.1, le=5.0)
    stride_world_units: float | None = Field(default=None, gt=20.0, le=800.0)
    lift_height: float | None = Field(default=None, ge=5.0, le=200.0)
    torso_lean_deg: float | None = Field(default=None, ge=-35.0, le=45.0)
    stance_fraction: float | None = Field(default=None, gt=0.2, lt=0.85)
    roll_deg: float = Field(default=22.0, ge=0.0, le=60.0)
    facing: Literal["right", "left"] = "right"
    use_bridge: bool = False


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
