from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.services.sprite_forge_bridge import (
    build_finish_argv,
    build_matte_argv,
    build_package_argv,
    build_selection_argv,
    locate_forge_scripts,
    parse_forge_doctor_json,
    register_frames_foot_lock,
)


def _make_fake_skills_dir(root: Path) -> Path:
    for skill in ("generate2dsprite", "video2dsprite", "codeart2d", "generate2dmedia"):
        (root / skill).mkdir(parents=True, exist_ok=True)
        (root / skill / "SKILL.md").write_text(f"# {skill}\n", encoding="utf-8")
    for rel in (
        "generate2dmedia/scripts/forge_doctor.py",
        "video2dsprite/scripts/video2dsprite.py",
        "video2dsprite/scripts/gait_loop.py",
        "video2dsprite/scripts/retime.py",
        "video2dsprite/scripts/finish_frames.py",
        "video2dsprite/scripts/engine_export.py",
        "generate2dsprite/scripts/master_still.py",
    ):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# stub\n", encoding="utf-8")
    return root


def test_parse_forge_doctor_json_extracts_all_flags(tmp_path: Path) -> None:
    skills_dir = _make_fake_skills_dir(tmp_path / "skills")
    sample: dict[str, Any] = {
        "overall": "OK",
        "checks": [
            {"id": "ffmpeg", "status": "OK"},
            {"id": "deps.numpy", "status": "OK"},
            {"id": "deps.scipy", "status": "OK"},
        ],
        "apiKeys": {"xai": True, "fal": False, "byteplus": True},
        "routes": {"clip": {"route": "ffmpeg", "status": "ready"}},
    }
    status = parse_forge_doctor_json(sample, skills_dir)
    assert status.available is True
    assert status.skills_count == 4
    assert status.ffmpeg_ok is True
    assert status.numpy_ok is True
    assert status.scipy_ok is True
    assert status.clip_upload_ready is True
    assert status.video_api_routes == {"xai": True, "fal": False, "byteplus": True}


def test_doctor_endpoint_missing_dir_returns_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EZY_RIG_SPRITE_FORGE_DIR", str(tmp_path / "does-not-exist"))
    client = TestClient(create_app())
    resp = client.get("/api/sprite-forge/doctor")
    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is False
    assert data["error"] is not None


def test_cli_argv_builders_cover_loop_oneshot_and_hibit(tmp_path: Path) -> None:
    skills_dir = _make_fake_skills_dir(tmp_path / "skills")
    scripts = locate_forge_scripts(skills_dir)
    video = tmp_path / "run.mp4"
    video.write_bytes(b"mp4")
    ref = tmp_path / "master.png"
    ref.write_bytes(b"png")

    matte = build_matte_argv(
        scripts,
        video_path=video,
        output_dir=tmp_path / "m",
        action="run",
        fps=16,
        reference_path=ref,
    )
    assert "process" in matte and "--matte" in matte and "--reference" in matte

    loop_sel = build_selection_argv(
        scripts,
        frames_dir=tmp_path / "reg",
        output_dir=tmp_path / "sel",
        action="run",
        fps=16,
        frame_count=16,
    )
    assert str(scripts.gait_loop) in loop_sel and "--state" in loop_sel

    attack_sel = build_selection_argv(
        scripts,
        frames_dir=tmp_path / "reg",
        output_dir=tmp_path / "sel2",
        action="attack",
        fps=16,
        frame_count=12,
    )
    assert (
        str(scripts.retime) in attack_sel and "--policy" in attack_sel and "oneshot" in attack_sel
    )

    hd_fin = build_finish_argv(
        scripts,
        frames_dir=tmp_path / "reg",
        output_dir=tmp_path / "fin_hd",
        action="run",
        finish="hd",
        target_height=256,
        lock_feet=True,
        colour_lock=True,
        master_rgba_path=None,
    )
    assert "hd" in hd_fin and "--colour-lock" in hd_fin and "rest" in hd_fin

    hibit_fin = build_finish_argv(
        scripts,
        frames_dir=tmp_path / "reg",
        output_dir=tmp_path / "fin_hibit",
        action="run",
        finish="hibit",
        target_height=80,
        lock_feet=True,
        colour_lock=True,
        master_rgba_path=ref,
    )
    assert "hibit" in hibit_fin and "--colour-lock" not in hibit_fin

    pkg = build_package_argv(
        scripts,
        clean_dir=tmp_path / "fin_hibit" / "frames",
        output_dir=tmp_path / "pkg",
        action="run",
        finish="pixel",
        fps=12,
        source_size=(80, 80),
        source_anchor=(40, 79),
    )
    assert "--pixel-art" in pkg and "--sampling" in pkg and "nearest" in pkg


def test_upload_clip_rejects_bad_ext_and_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EZY_RIG_WORKSPACE_ROOT", str(tmp_path / "ws"))
    client = TestClient(create_app())
    proj = client.post("/api/projects", json={"name": "SF Test", "style": "ghibli_2d"}).json()
    pid = proj["id"]

    bad_ext = client.post(
        f"/api/projects/{pid}/sprite-forge/upload-clip",
        files={"file": ("evil.exe", b"nope", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    good = client.post(
        f"/api/projects/{pid}/sprite-forge/upload-clip",
        files={"file": ("hero_run.mp4", b"\x00\x00\x00\x18ftypmp42", "video/mp4")},
    )
    assert good.status_code == 200
    assert good.json()["filename"] == "hero_run.mp4"

    listed = client.get(f"/api/projects/{pid}/sprite-forge/clips").json()
    assert len(listed["clips"]) == 1

    # Traversal attempt in stream request
    traversal = client.post(
        f"/api/projects/{pid}/sprite-forge/video-to-sprite/stream",
        json={"clip_filename": "../../etc/passwd", "action": "run"},
    )
    assert traversal.status_code in (400, 404, 503)


def test_register_frames_foot_lock_pins_bottom_y(tmp_path: Path) -> None:
    clean_dir = tmp_path / "clean"
    out_dir = tmp_path / "reg"
    clean_dir.mkdir()
    for idx, bottom_y in enumerate((50, 56, 52)):
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        for y in range(bottom_y - 20, bottom_y):
            for x in range(24, 40):
                img.putpixel((x, y), (200, 100, 50, 255))
        img.save(clean_dir / f"clean_{idx:04d}.png")

    info = register_frames_foot_lock(clean_dir, out_dir, lock_feet=True)
    assert info["frames"] == 3
    assert info["locked_feet"] is True
    bottoms = []
    for p in sorted(out_dir.glob("*.png")):
        with Image.open(p) as im:
            bbox = im.getbbox()
            assert bbox is not None
            bottoms.append(bbox[3])
    assert len(set(bottoms)) == 1
    assert json.dumps(info)
