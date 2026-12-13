from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from app.security import safe_resolve, validate_slug

_STYLE_TEXTURE_FILTER: dict[str, int] = {
    "pixel_art": 1,  # CanvasItem.TEXTURE_FILTER_NEAREST
    "ghibli_2d": 2,  # CanvasItem.TEXTURE_FILTER_LINEAR
}


@dataclass(frozen=True)
class _FrameRect:
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class _StateAnim:
    name: str
    fps: float
    loop: bool
    frames: list[_FrameRect]


def normalize_res_mount(res_mount: str) -> str:
    """Validate and normalize a Godot `res://` mount path, rejecting `..` traversal."""
    if not res_mount or "\x00" in res_mount or "\\" in res_mount:
        raise ValueError(f"Invalid res_mount: '{res_mount}'")
    raw = res_mount.strip()
    if raw.startswith("res://"):
        raw = raw[len("res://") :]
    raw = raw.strip("/")
    parts = [part for part in raw.split("/") if part]
    if any(part in (".", "..") for part in parts):
        raise ValueError(f"res_mount must not contain relative segments: '{res_mount}'")
    if not parts:
        return "res://"
    return "res://" + "/".join(parts)


def _join_res(mount: str, filename: str) -> str:
    if mount == "res://":
        return f"res://{filename}"
    return f"{mount}/{filename}"


def _parse_rect(raw: dict[str, Any]) -> _FrameRect:
    return _FrameRect(
        x=int(raw["x"]),
        y=int(raw["y"]),
        w=int(raw.get("w", raw.get("width", 0))),
        h=int(raw.get("h", raw.get("height", 0))),
    )


def _load_from_manifest(run_dir: Path) -> tuple[bytes, list[_StateAnim]] | None:
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        return None

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    atlas_rel = (
        manifest.get("sprite_sheet_alpha")
        or manifest.get("game_input")
        or "sprite-sheet-alpha.png"
    )
    atlas_path = safe_resolve(run_dir, str(atlas_rel))
    if not atlas_path.is_file():
        return None

    anims: list[_StateAnim] = []

    # Shape 1: sprite-gen native `frame_layout.rows` + `animation.rows`
    frame_layout_rows = (manifest.get("frame_layout") or {}).get("rows")
    animation_rows = (manifest.get("animation") or {}).get("rows") or {}
    if isinstance(frame_layout_rows, dict) and frame_layout_rows:
        for state_name, rects_raw in frame_layout_rows.items():
            if not isinstance(rects_raw, list) or not rects_raw:
                continue
            meta = animation_rows.get(state_name) or {}
            fps = float(meta.get("fps", 8.0) or 8.0)
            loop = bool(meta.get("loop", True))
            anims.append(
                _StateAnim(
                    name=str(state_name),
                    fps=fps,
                    loop=loop,
                    frames=[_parse_rect(r) for r in rects_raw],
                )
            )

    # Shape 2: `states` or `animations` dict with inline `frames`
    if not anims:
        container = manifest.get("states") or manifest.get("animations")
        if isinstance(container, dict):
            for state_name, info in container.items():
                if not isinstance(info, dict):
                    continue
                frames_raw = info.get("frames")
                if not isinstance(frames_raw, list) or not frames_raw:
                    continue
                anims.append(
                    _StateAnim(
                        name=str(state_name),
                        fps=float(info.get("fps", 8.0) or 8.0),
                        loop=bool(info.get("loop", True)),
                        frames=[_parse_rect(r) for r in frames_raw],
                    )
                )

    if not anims:
        return None
    return atlas_path.read_bytes(), anims


def _load_from_frames_dir(run_dir: Path) -> tuple[bytes, list[_StateAnim]]:
    frames_root = run_dir / "frames"
    if not frames_root.is_dir():
        raise FileNotFoundError(
            f"Neither manifest.json+atlas nor frames/ directory found in '{run_dir}'"
        )

    state_images: list[tuple[str, list[Image.Image]]] = []
    max_w = 0
    max_h = 0
    max_cols = 0

    for state_dir in sorted(p for p in frames_root.iterdir() if p.is_dir()):
        pngs = sorted(state_dir.glob("*.png"))
        if not pngs:
            continue
        loaded: list[Image.Image] = []
        for png in pngs:
            with Image.open(png) as img:
                rgba = img.convert("RGBA")
                max_w = max(max_w, rgba.width)
                max_h = max(max_h, rgba.height)
                loaded.append(rgba)
        max_cols = max(max_cols, len(loaded))
        state_images.append((state_dir.name, loaded))

    if not state_images or max_w <= 0 or max_h <= 0:
        raise FileNotFoundError(f"No extracted PNG frames found under '{frames_root}'")

    atlas = Image.new("RGBA", (max_cols * max_w, len(state_images) * max_h), (0, 0, 0, 0))
    anims: list[_StateAnim] = []

    for row_idx, (state_name, imgs) in enumerate(state_images):
        rects: list[_FrameRect] = []
        for col_idx, img in enumerate(imgs):
            left = col_idx * max_w
            top = row_idx * max_h
            atlas.alpha_composite(img, (left, top))
            rects.append(_FrameRect(x=left, y=top, w=max_w, h=max_h))
        anims.append(_StateAnim(name=state_name, fps=8.0, loop=True, frames=rects))

    buf = io.BytesIO()
    atlas.save(buf, format="PNG")
    return buf.getvalue(), anims


def _build_tres(
    character_id: str,
    atlas_res_path: str,
    anims: list[_StateAnim],
) -> str:
    # Deduplicate AtlasTexture sub-resources by (x, y, w, h)
    sub_ids: dict[_FrameRect, str] = {}
    sub_blocks: list[str] = []

    for anim in anims:
        for idx, rect in enumerate(anim.frames):
            if rect not in sub_ids:
                sub_id = f"AtlasTexture_{anim.name}_{idx}"
                sub_ids[rect] = sub_id
                sub_blocks.append(
                    f'[sub_resource type="AtlasTexture" id="{sub_id}"]\n'
                    f'atlas = ExtResource("1_atlas")\n'
                    f"region = Rect2({rect.x}, {rect.y}, {rect.w}, {rect.h})"
                )

    load_steps = 1 + len(sub_blocks) + 1
    anim_entries: list[str] = []
    for anim in anims:
        frame_entries = ", ".join(
            '{\n"duration": 1.0,\n'
            f'"texture": SubResource("{sub_ids[rect]}")\n'
            "}"
            for rect in anim.frames
        )
        loop_literal = "true" if anim.loop else "false"
        anim_entries.append(
            "{\n"
            f'"frames": [{frame_entries}],\n'
            f'"loop": {loop_literal},\n'
            f'"name": &"{anim.name}",\n'
            f'"speed": {anim.fps:.1f}\n'
            "}"
        )

    lines = [
        f'[gd_resource type="SpriteFrames" load_steps={load_steps} format=3]',
        "",
        f'[ext_resource type="Texture2D" path="{atlas_res_path}" id="1_atlas"]',
        "",
        "\n\n".join(sub_blocks),
        "",
        "[resource]",
        f"animations = [{', '.join(anim_entries)}]",
        "",
    ]
    return "\n".join(lines)


def _build_tscn(
    character_id: str,
    tres_res_path: str,
    texture_filter: int,
    default_anim: str,
) -> str:
    node_name = "".join(part.capitalize() for part in character_id.replace("-", "_").split("_"))
    if not node_name:
        node_name = "CharacterSprite"
    return (
        "[gd_scene load_steps=2 format=3]\n"
        "\n"
        f'[ext_resource type="SpriteFrames" path="{tres_res_path}" id="1_frames"]\n'
        "\n"
        f'[node name="{node_name}" type="AnimatedSprite2D"]\n'
        f"texture_filter = {texture_filter}\n"
        'sprite_frames = ExtResource("1_frames")\n'
        f'animation = &"{default_anim}"\n'
    )


def export_godot_spriteframes_zip(
    run_dir: Path,
    out_zip: Path,
    character_id: str,
    style: str,
    res_mount: str = "res://assets/sprites",
) -> dict[str, Any]:
    """Export a sprite-gen run into a Godot 4 `.tres` + `.tscn` + atlas PNG ZIP."""
    validate_slug(character_id)
    if style not in _STYLE_TEXTURE_FILTER:
        raise ValueError(f"Unsupported style '{style}'; expected 'pixel_art' or 'ghibli_2d'")
    normalized_mount = normalize_res_mount(res_mount)
    texture_filter = _STYLE_TEXTURE_FILTER[style]

    resolved_run = run_dir.resolve()
    loaded = _load_from_manifest(resolved_run)
    if loaded is None:
        atlas_bytes, anims = _load_from_frames_dir(resolved_run)
    else:
        atlas_bytes, anims = loaded

    atlas_filename = f"{character_id}_atlas.png"
    tres_filename = f"{character_id}.tres"
    tscn_filename = f"{character_id}.tscn"

    atlas_res_path = _join_res(normalized_mount, atlas_filename)
    tres_res_path = _join_res(normalized_mount, tres_filename)

    state_names = [a.name for a in anims]
    default_anim = "idle" if "idle" in state_names else state_names[0]

    tres_content = _build_tres(character_id, atlas_res_path, anims)
    tscn_content = _build_tscn(character_id, tres_res_path, texture_filter, default_anim)

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(tres_filename, tres_content.encode("utf-8"))
        zf.writestr(tscn_filename, tscn_content.encode("utf-8"))
        zf.writestr(atlas_filename, atlas_bytes)

    total_frames = sum(len(a.frames) for a in anims)
    return {
        "zip_path": str(out_zip.resolve()),
        "character_id": character_id,
        "style": style,
        "texture_filter": texture_filter,
        "res_mount": normalized_mount,
        "states": state_names,
        "frame_count": total_frames,
        "files": [tres_filename, tscn_filename, atlas_filename],
    }
