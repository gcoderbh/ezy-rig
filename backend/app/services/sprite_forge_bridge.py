from __future__ import annotations

import asyncio
import json
import math
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from app.config import Settings
from app.models import SpriteForgeAction, SpriteForgeFinish, SpriteForgeStatus

KNOWN_SKILLS = (
    "generate2dsprite",
    "video2dsprite",
    "codeart2d",
    "generate2dmedia",
    "generate2dmap",
)
LOOP_ACTIONS = frozenset({"idle", "walk", "run"})
ALLOWED_VIDEO_EXTS = frozenset({".mp4", ".mov", ".webm"})


@dataclass(frozen=True)
class ForgeScripts:
    root: Path
    forge_doctor: Path
    video2dsprite: Path
    gait_loop: Path
    retime: Path
    finish_frames: Path
    engine_export: Path
    master_still: Path


def locate_forge_scripts(skills_dir: Path) -> ForgeScripts:
    root = skills_dir.expanduser().resolve()
    return ForgeScripts(
        root=root,
        forge_doctor=root / "generate2dmedia" / "scripts" / "forge_doctor.py",
        video2dsprite=root / "video2dsprite" / "scripts" / "video2dsprite.py",
        gait_loop=root / "video2dsprite" / "scripts" / "gait_loop.py",
        retime=root / "video2dsprite" / "scripts" / "retime.py",
        finish_frames=root / "video2dsprite" / "scripts" / "finish_frames.py",
        engine_export=root / "video2dsprite" / "scripts" / "engine_export.py",
        master_still=root / "generate2dsprite" / "scripts" / "master_still.py",
    )


def missing_required_scripts(scripts: ForgeScripts) -> list[str]:
    required = [
        scripts.forge_doctor,
        scripts.video2dsprite,
        scripts.gait_loop,
        scripts.retime,
        scripts.finish_frames,
        scripts.engine_export,
        scripts.master_still,
    ]
    return [str(p) for p in required if not p.is_file()]


def count_present_skills(skills_dir: Path) -> int:
    root = skills_dir.expanduser().resolve()
    return sum(1 for name in KNOWN_SKILLS if (root / name / "SKILL.md").is_file())


def parse_forge_doctor_json(raw: dict[str, Any], skills_dir: Path) -> SpriteForgeStatus:
    checks_by_id = {
        str(item.get("id")): str(item.get("status", ""))
        for item in (raw.get("checks") or [])
        if isinstance(item, dict)
    }
    api_keys = raw.get("apiKeys") or {}
    routes = raw.get("routes") or {}
    clip_route = routes.get("clip") or {}

    ffmpeg_ok = checks_by_id.get("ffmpeg") == "OK"
    numpy_ok = checks_by_id.get("deps.numpy") == "OK"
    scipy_ok = checks_by_id.get("deps.scipy") == "OK"
    overall = str(raw.get("overall") or "UNKNOWN")
    clip_ready = clip_route.get("status") == "ready" or ffmpeg_ok
    skills_count = count_present_skills(skills_dir)

    video_api_routes = {
        "xai": bool(api_keys.get("xai", False)),
        "fal": bool(api_keys.get("fal", False)),
        "byteplus": bool(api_keys.get("byteplus", False)),
    }
    available = overall in ("OK", "WARN") and ffmpeg_ok and numpy_ok and skills_count >= 3
    return SpriteForgeStatus(
        available=available,
        skills_dir=str(skills_dir.expanduser().resolve()),
        skills_count=skills_count,
        overall=overall,
        ffmpeg_ok=ffmpeg_ok,
        numpy_ok=numpy_ok,
        scipy_ok=scipy_ok,
        video_api_routes=video_api_routes,
        clip_upload_ready=clip_ready,
    )


async def probe_sprite_forge(settings: Settings) -> SpriteForgeStatus:
    scripts = locate_forge_scripts(settings.sprite_forge_dir)
    missing = missing_required_scripts(scripts)
    if missing:
        return SpriteForgeStatus(
            available=False,
            skills_dir=str(scripts.root),
            skills_count=count_present_skills(scripts.root),
            error=f"Missing agent-sprite-forge scripts: {missing[0]}",
        )
    env = {**os.environ, "PYTHONUTF8": "1"}
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(scripts.forge_doctor),
            "--host-tools",
            "none",
            "--json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=10.0)
        text = stdout.decode("utf-8", errors="replace").strip()
        lines = [line for line in text.splitlines() if line.strip().startswith("{")]
        if not lines:
            err = stderr.decode("utf-8", errors="replace").strip() or text
            return SpriteForgeStatus(
                available=False,
                skills_dir=str(scripts.root),
                skills_count=count_present_skills(scripts.root),
                error=err or f"forge_doctor exited with {proc.returncode}",
            )
        parsed = json.loads(lines[-1])
        return parse_forge_doctor_json(parsed, scripts.root)
    except Exception as exc:
        return SpriteForgeStatus(
            available=False,
            skills_dir=str(scripts.root),
            skills_count=count_present_skills(scripts.root),
            error=str(exc),
        )


def default_target_height(finish: SpriteForgeFinish, requested: int | None) -> int:
    if requested is not None:
        return requested
    return 256 if finish == "hd" else 80


def has_transparency(image_path: Path) -> bool:
    try:
        with Image.open(image_path) as img:
            rgba = img.convert("RGBA")
            alpha = np.asarray(rgba)[:, :, 3]
            return bool(np.any(alpha < 250))
    except Exception:
        return False


def build_matte_argv(
    scripts: ForgeScripts,
    *,
    video_path: Path,
    output_dir: Path,
    action: SpriteForgeAction,
    fps: int,
    reference_path: Path | None = None,
) -> list[str]:
    argv = [
        sys.executable,
        str(scripts.video2dsprite),
        "process",
        "--video",
        str(video_path),
        "--output-dir",
        str(output_dir),
        "--name",
        action,
        "--fps",
        str(fps),
        "--matte",
        "soft",
    ]
    if reference_path is not None and reference_path.is_file():
        argv.extend(["--reference", str(reference_path)])
    return argv


def build_selection_argv(
    scripts: ForgeScripts,
    *,
    frames_dir: Path,
    output_dir: Path,
    action: SpriteForgeAction,
    fps: int,
    frame_count: int,
    force_retime: bool = False,
) -> list[str]:
    if action in LOOP_ACTIONS and not force_retime:
        argv = [
            sys.executable,
            str(scripts.gait_loop),
            "select",
            "--frames-dir",
            str(frames_dir),
            "--fps",
            str(fps),
            "--output-dir",
            str(output_dir),
            "--kind",
            "idle" if action == "idle" else "gait",
        ]
        if action in ("walk", "run"):
            argv.extend(["--state", action])
        return argv
    policy = "cycle" if action in LOOP_ACTIONS else "oneshot"
    return [
        sys.executable,
        str(scripts.retime),
        "--frames-dir",
        str(frames_dir),
        "--fps",
        str(fps),
        "--output-dir",
        str(output_dir),
        "--kind",
        action,
        "--range",
        f"0:{max(frame_count, 1)}",
        "--policy",
        policy,
    ]


def build_finish_argv(
    scripts: ForgeScripts,
    *,
    frames_dir: Path,
    output_dir: Path,
    action: SpriteForgeAction,
    finish: SpriteForgeFinish,
    target_height: int,
    lock_feet: bool,
    colour_lock: bool,
    master_rgba_path: Path | None = None,
) -> list[str]:
    loop_policy = "cycle" if action in LOOP_ACTIONS else "oneshot"
    argv = [
        sys.executable,
        str(scripts.finish_frames),
        finish,
        "--frames",
        str(frames_dir),
        "--output-dir",
        str(output_dir),
        "--target-height",
        str(target_height),
        "--anchor",
        "feet" if lock_feet else "center",
        "--loop-policy",
        loop_policy,
        "--clip",
        action,
    ]
    if colour_lock and finish in ("hd", "pixel"):
        lock_target = (
            str(master_rgba_path)
            if master_rgba_path is not None and master_rgba_path.is_file()
            else "rest"
        )
        argv.extend(["--colour-lock", lock_target])
    return argv


def build_package_argv(
    scripts: ForgeScripts,
    *,
    clean_dir: Path,
    output_dir: Path,
    action: SpriteForgeAction,
    finish: SpriteForgeFinish,
    fps: int,
    source_size: tuple[int, int],
    source_anchor: tuple[int, int],
    selection_path: Path | None = None,
) -> list[str]:
    loop_policy = "cycle" if action in LOOP_ACTIONS else "oneshot"
    argv = [
        sys.executable,
        str(scripts.engine_export),
        "package",
        "--clean-dir",
        str(clean_dir),
        "--output-dir",
        str(output_dir),
        "--name",
        action,
        "--fps",
        str(fps),
        "--source-size",
        f"{source_size[0]},{source_size[1]}",
        "--source-anchor",
        f"{source_anchor[0]},{source_anchor[1]}",
        "--formats",
        "png",
        "--loop-policy",
        loop_policy,
        "--allow-key-residue",
    ]
    if selection_path is not None and selection_path.is_file():
        argv.extend(["--selection", str(selection_path)])
    if finish in ("pixel", "hibit"):
        argv.extend(["--pixel-art", "--sampling", "nearest"])
    return argv


def register_frames_foot_lock(
    clean_dir: Path,
    out_frames_dir: Path,
    *,
    lock_feet: bool = True,
) -> dict[str, Any]:
    """Deterministic fixed-canvas registration pinning the bottom visible foot row."""
    out_frames_dir.mkdir(parents=True, exist_ok=True)
    pngs = sorted(clean_dir.glob("*.png"))
    if not pngs:
        raise FileNotFoundError(f"No keyed PNG frames found in '{clean_dir}'")

    if not lock_feet:
        for src in pngs:
            shutil.copy2(src, out_frames_dir / src.name)
        with Image.open(pngs[0]) as first:
            w, h = first.size
        return {"frames": len(pngs), "locked_feet": False, "canvas": [w, h], "max_shift_y": 0}

    loaded: list[tuple[str, Image.Image, tuple[int, int, int, int] | None]] = []
    canvas_w = 0
    canvas_h = 0
    foot_ys: list[int] = []

    for src in pngs:
        with Image.open(src) as img:
            rgba = img.convert("RGBA")
            canvas_w = max(canvas_w, rgba.width)
            canvas_h = max(canvas_h, rgba.height)
            bbox = rgba.getbbox()
            if bbox is not None:
                foot_ys.append(bbox[3])
            loaded.append((src.name, rgba, bbox))

    target_foot_y = int(round(float(np.median(foot_ys)))) if foot_ys else canvas_h - 4
    max_shift_y = 0

    for name, rgba, bbox in loaded:
        dy = (target_foot_y - bbox[3]) if bbox is not None else 0
        max_shift_y = max(max_shift_y, abs(dy))
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        dx = (canvas_w - rgba.width) // 2
        canvas.alpha_composite(rgba, (dx, dy))
        canvas.save(out_frames_dir / name, format="PNG")

    return {
        "frames": len(loaded),
        "locked_feet": True,
        "canvas": [canvas_w, canvas_h],
        "target_foot_y": target_foot_y,
        "max_shift_y": max_shift_y,
    }


def load_selected_frame_paths(
    finish_frames_dir: Path,
    selection_path: Path | None,
) -> list[Path]:
    all_pngs = sorted(finish_frames_dir.glob("*.png"))
    if not all_pngs:
        return []
    if selection_path is None or not selection_path.is_file():
        return all_pngs
    try:
        sel = json.loads(selection_path.read_text(encoding="utf-8"))
        names = sel.get("frames") or []
        by_name = {p.name: p for p in all_pngs}
        ordered = [by_name[str(n)] for n in names if str(n) in by_name]
        if ordered:
            return ordered
    except Exception:
        pass
    return all_pngs


def build_preview_sheet_and_gif(
    frame_paths: list[Path],
    sheet_path: Path,
    gif_path: Path,
    fps: int,
) -> None:
    if not frame_paths:
        return
    images = [Image.open(p).convert("RGBA") for p in frame_paths]
    w, h = images[0].size
    cols = min(len(images), 8)
    rows = math.ceil(len(images) / cols)
    sheet = Image.new("RGBA", (cols * w, rows * h), (18, 22, 32, 255))
    for idx, img in enumerate(images):
        r, c = divmod(idx, cols)
        sheet.alpha_composite(img, (c * w, r * h))
    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(sheet_path, format="PNG")

    duration_ms = max(20, int(round(1000.0 / max(fps, 1))))
    gif_frames = []
    for img in images:
        bg = Image.new("RGBA", img.size, (18, 22, 32, 255))
        bg.alpha_composite(img)
        gif_frames.append(bg.convert("RGB").quantize(colors=256))
    gif_path.parent.mkdir(parents=True, exist_ok=True)
    gif_frames[0].save(
        gif_path,
        format="GIF",
        save_all=True,
        append_images=gif_frames[1:],
        duration=duration_ms,
        loop=0,
    )
