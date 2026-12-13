from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.services.godot_spriteframes import export_godot_spriteframes_zip
from app.services.spritegen_bridge import (
    CurationServerManager,
    build_spritegen_args,
)


def _make_rgba_atlas(path: Path, width: int = 128, height: int = 128) -> None:
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    # Draw distinct colored blocks for 2x2 grid of 64x64 cells
    colors = [
        ((0, 0), (255, 0, 0, 255)),
        ((64, 0), (0, 255, 0, 255)),
        ((0, 64), (0, 0, 255, 255)),
        ((64, 64), (255, 255, 0, 255)),
    ]
    for (ox, oy), color in colors:
        for x in range(ox + 8, ox + 56):
            for y in range(oy + 8, oy + 56):
                img.putpixel((x, y), color)
    img.save(path, format="PNG")


def test_build_prepare_args_pixel_unfake_and_safe_paths(tmp_path: Path) -> None:
    proj_dir = tmp_path / "proj"
    (proj_dir / "refs").mkdir(parents=True)
    (proj_dir / "spritegen").mkdir(parents=True)
    ref_file = proj_dir / "refs" / "hero.png"
    ref_file.write_bytes(b"png")

    args_on = build_spritegen_args(
        "prepare",
        project_dir=proj_dir,
        run_name="run_pixel",
        character_id="hero_knight",
        base_image="refs/hero.png",
        cell_size=64,
        style="pixel_art",
        description="16-bit knight",
        fit_pixel_unfake=True,
        force=True,
    )
    assert args_on[:4] == [sys.executable, "-m", "sprite_gen.cli", "prepare"]
    assert "--fit-pixel-unfake" in args_on
    assert "--no-fit-pixel-unfake" not in args_on
    assert "--base-image" in args_on
    assert str(ref_file.resolve()) in args_on
    assert "--force" in args_on

    args_off = build_spritegen_args(
        "prepare",
        project_dir=proj_dir,
        run_name="run_ghibli",
        character_id="hero_mage",
        fit_pixel_unfake=False,
    )
    assert "--no-fit-pixel-unfake" in args_off
    assert "--fit-pixel-unfake" not in args_off

    with pytest.raises(ValueError):
        build_spritegen_args(
            "prepare",
            project_dir=proj_dir,
            run_name="../escape",
            character_id="hero_knight",
        )

    with pytest.raises(ValueError):
        build_spritegen_args(
            "prepare",
            project_dir=proj_dir,
            run_name="valid_run",
            character_id="hero_knight",
            base_image="../../etc/passwd",
        )


def test_build_gen_set_uses_antigravity_provider(tmp_path: Path) -> None:
    proj_dir = tmp_path / "proj"
    (proj_dir / "spritegen").mkdir(parents=True)

    args = build_spritegen_args(
        "gen-set",
        project_dir=proj_dir,
        run_name="run_01",
    )
    expected_run_dir = str((proj_dir / "spritegen" / "run_01").resolve())
    assert args == [
        sys.executable,
        "-m",
        "sprite_gen.cli",
        "gen-set",
        "--run-dir",
        expected_run_dir,
        "--provider",
        "antigravity",
    ]


def test_godot_exporter_pixel_art_and_ghibli_filters(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_hero"
    run_dir.mkdir(parents=True)
    atlas_path = run_dir / "sprite-sheet-alpha.png"
    _make_rgba_atlas(atlas_path, 128, 128)

    manifest = {
        "characterId": "hero",
        "sprite_sheet_alpha": "sprite-sheet-alpha.png",
        "animation": {
            "cellWidth": 64,
            "cellHeight": 64,
            "columns": 2,
            "rows": {
                "idle": {"row": 0, "frames": 2, "fps": 6, "loop": True},
                "walk": {"row": 1, "frames": 2, "fps": 10, "loop": True},
            },
        },
        "frame_layout": {
            "sheetWidth": 128,
            "sheetHeight": 128,
            "cellWidth": 64,
            "cellHeight": 64,
            "rows": {
                "idle": [
                    {"x": 0, "y": 0, "w": 64, "h": 64},
                    {"x": 64, "y": 0, "w": 64, "h": 64},
                ],
                "walk": [
                    {"x": 0, "y": 64, "w": 64, "h": 64},
                    {"x": 64, "y": 64, "w": 64, "h": 64},
                ],
            },
        },
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    # 1. pixel_art -> texture_filter = 1
    out_pixel = tmp_path / "hero_pixel.zip"
    res_pixel = export_godot_spriteframes_zip(
        run_dir=run_dir,
        out_zip=out_pixel,
        character_id="hero",
        style="pixel_art",
        res_mount="res://assets/sprites/",
    )
    assert res_pixel["texture_filter"] == 1
    assert res_pixel["res_mount"] == "res://assets/sprites"
    assert res_pixel["frame_count"] == 4

    with zipfile.ZipFile(out_pixel, "r") as zf:
        names = set(zf.namelist())
        assert {"hero.tres", "hero.tscn", "hero_atlas.png"} == names
        tres_text = zf.read("hero.tres").decode("utf-8")
        tscn_text = zf.read("hero.tscn").decode("utf-8")

    assert '[gd_resource type="SpriteFrames"' in tres_text
    assert "format=3]" in tres_text
    assert 'path="res://assets/sprites/hero_atlas.png"' in tres_text
    assert "region = Rect2(0, 0, 64, 64)" in tres_text
    assert "region = Rect2(64, 0, 64, 64)" in tres_text
    assert "region = Rect2(0, 64, 64, 64)" in tres_text
    assert "region = Rect2(64, 64, 64, 64)" in tres_text
    assert '&"idle"' in tres_text
    assert '&"walk"' in tres_text

    assert "[gd_scene" in tscn_text
    assert "format=3]" in tscn_text
    assert 'type="AnimatedSprite2D"' in tscn_text
    assert "texture_filter = 1" in tscn_text
    assert 'path="res://assets/sprites/hero.tres"' in tscn_text

    # 2. ghibli_2d -> texture_filter = 2
    out_ghibli = tmp_path / "hero_ghibli.zip"
    res_ghibli = export_godot_spriteframes_zip(
        run_dir=run_dir,
        out_zip=out_ghibli,
        character_id="hero",
        style="ghibli_2d",
        res_mount="/characters/hero/",
    )
    assert res_ghibli["texture_filter"] == 2
    assert res_ghibli["res_mount"] == "res://characters/hero"
    with zipfile.ZipFile(out_ghibli, "r") as zf:
        tscn_ghibli = zf.read("hero.tscn").decode("utf-8")
    assert "texture_filter = 2" in tscn_ghibli
    assert 'path="res://characters/hero/hero.tres"' in tscn_ghibli

    # 3. res_mount traversal must raise ValueError
    with pytest.raises(ValueError):
        export_godot_spriteframes_zip(
            run_dir=run_dir,
            out_zip=tmp_path / "bad.zip",
            character_id="hero",
            style="pixel_art",
            res_mount="res://assets/../../escape",
        )


def test_godot_exporter_fallback_frames_dir(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_fallback"
    idle_dir = run_dir / "frames" / "idle"
    idle_dir.mkdir(parents=True)
    for i in range(2):
        img = Image.new("RGBA", (32, 32), (100 * (i + 1), 50, 200, 255))
        img.save(idle_dir / f"frame_{i:02d}.png")

    out_zip = tmp_path / "fallback.zip"
    result = export_godot_spriteframes_zip(
        run_dir=run_dir,
        out_zip=out_zip,
        character_id="slime",
        style="pixel_art",
    )
    assert result["states"] == ["idle"]
    assert result["frame_count"] == 2
    with zipfile.ZipFile(out_zip, "r") as zf:
        tres = zf.read("slime.tres").decode("utf-8")
    assert "region = Rect2(0, 0, 32, 32)" in tres
    assert "region = Rect2(32, 0, 32, 32)" in tres


def test_spritegen_sse_stream_and_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EZY_RIG_WORKSPACE_ROOT", str(tmp_path))
    app = create_app()
    client = TestClient(app)

    created = client.post("/api/projects", json={"name": "Knight", "style": "pixel_art"})
    assert created.status_code == 201
    project_id = created.json()["id"]

    # Patch build_spritegen_args to run a fast, deterministic python snippet
    fast_cmd = [
        sys.executable,
        "-c",
        "import sys; print('extract line 1', flush=True); print('extract line 2', flush=True)",
    ]
    with patch("app.routers.spritegen.build_spritegen_args", return_value=fast_cmd):
        with client.stream(
            "POST",
            f"/api/projects/{project_id}/spritegen/extract",
            json={"run_name": "run_01", "decontam": "auto"},
        ) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

    assert "event: job_start" in body
    assert "event: log" in body
    assert "extract line 1" in body
    assert "extract line 2" in body
    assert "event: done" in body
    # JobRegistry should have cleaned up the finished job
    assert len(app.state.job_registry._jobs) == 0


def test_curation_manager_status_when_not_started() -> None:
    mgr = CurationServerManager()
    st = mgr.status("proj-1")
    assert st["running"] is False
    assert st["port"] is None
    stopped = mgr.stop("proj-1")
    assert stopped["running"] is False


@pytest.mark.asyncio
async def test_stream_spritegen_command_cancel(tmp_path: Path) -> None:
    from app.services.job_registry import JobRegistry
    from app.services.spritegen_bridge import stream_spritegen_command

    registry = JobRegistry()
    cmd = [
        sys.executable,
        "-c",
        "import time; print('started', flush=True); time.sleep(30)",
    ]
    events: list[str] = []
    async for chunk in stream_spritegen_command(cmd, tmp_path, "job-cancel-1", registry):
        events.append(chunk)
        if "event: log" in chunk:
            assert registry.cancel("job-cancel-1") is True

    combined = "".join(events)
    assert "event: job_start" in combined
    assert "event: log" in combined
    assert "event: cancelled" in combined
    assert registry.cancel("job-cancel-1") is False


def test_spritegen_router_frames_and_export_godot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EZY_RIG_WORKSPACE_ROOT", str(tmp_path))
    app = create_app()
    client = TestClient(app)

    created = client.post("/api/projects", json={"name": "Hero", "style": "ghibli_2d"})
    assert created.status_code == 201
    project_id = created.json()["id"]

    run_dir = tmp_path / "projects" / project_id / "spritegen" / "run_alpha"
    idle_dir = run_dir / "frames" / "idle"
    idle_dir.mkdir(parents=True)
    Image.new("RGBA", (64, 64), (10, 20, 30, 255)).save(idle_dir / "00.png")
    _make_rgba_atlas(run_dir / "sprite-sheet-alpha.png", 128, 128)

    frames_resp = client.get(f"/api/projects/{project_id}/spritegen/runs/run_alpha/frames")
    assert frames_resp.status_code == 200
    fdata = frames_resp.json()
    assert fdata["atlas_url"].endswith("/spritegen/run_alpha/sprite-sheet-alpha.png")
    assert "idle" in fdata["states"]
    assert len(fdata["states"]["idle"]) == 1

    # Export Godot ZIP (falls back to frames/idle/*.png and uses project's ghibli_2d style)
    exp_resp = client.post(
        f"/api/projects/{project_id}/spritegen/export-godot",
        json={"run_name": "run_alpha", "character_id": "hero", "res_mount": "res://sprites/hero"},
    )
    assert exp_resp.status_code == 200
    edata = exp_resp.json()
    assert edata["texture_filter"] == 2
    assert edata["download_url"].startswith(f"/api/projects/{project_id}/files/exports/")

    dl_resp = client.get(edata["download_url"])
    assert dl_resp.status_code == 200
    assert len(dl_resp.content) > 0

    # Bad res_mount returns 400
    bad_resp = client.post(
        f"/api/projects/{project_id}/spritegen/export-godot",
        json={"run_name": "run_alpha", "character_id": "hero", "res_mount": "res://../bad"},
    )
    assert bad_resp.status_code == 400

