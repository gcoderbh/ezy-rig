from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from app.models import OpenBoneGaitRequest
from app.services.openbone_gait import (
    generate_zero_drift_gait,
    render_travel_verification_strip,
    upsert_animation_in_doc,
)


def _sample_obone_doc() -> dict[str, Any]:
    return {
        "format": "open-bone",
        "version": 1,
        "name": "Test Knight",
        "width": 800,
        "height": 600,
        "originX": 400,
        "originY": 60,
        "skeleton": {
            "bones": [
                {
                    "id": "b_root",
                    "name": "root",
                    "parent": None,
                    "x": 0,
                    "y": 0,
                    "rotation": 0,
                    "length": 0,
                },
                {
                    "id": "b_hip",
                    "name": "hip",
                    "parent": "b_root",
                    "x": 0,
                    "y": 248,
                    "rotation": 90,
                    "length": 44,
                },
                {
                    "id": "b_torso",
                    "name": "torso",
                    "parent": "b_hip",
                    "x": 44,
                    "y": 0,
                    "rotation": 0,
                    "length": 124,
                },
                {
                    "id": "b_head",
                    "name": "head",
                    "parent": "b_torso",
                    "x": 140,
                    "y": 0,
                    "rotation": 0,
                    "length": 88,
                },
                {
                    "id": "b_af_u",
                    "name": "arm_f_upper",
                    "parent": "b_torso",
                    "x": 100,
                    "y": 35,
                    "rotation": 172,
                    "length": 88,
                },
                {
                    "id": "b_af_l",
                    "name": "arm_f_lower",
                    "parent": "b_af_u",
                    "x": 88,
                    "y": 0,
                    "rotation": 12,
                    "length": 84,
                },
                {
                    "id": "b_sw",
                    "name": "sword",
                    "parent": "b_af_l",
                    "x": 76,
                    "y": 0,
                    "rotation": -26,
                    "length": 195,
                },
                {
                    "id": "b_ab_u",
                    "name": "arm_b_upper",
                    "parent": "b_torso",
                    "x": 98,
                    "y": -32,
                    "rotation": -166,
                    "length": 82,
                },
                {
                    "id": "b_ab_l",
                    "name": "arm_b_lower",
                    "parent": "b_ab_u",
                    "x": 82,
                    "y": 0,
                    "rotation": 4,
                    "length": 82,
                },
                {
                    "id": "b_lf_t",
                    "name": "leg_f_thigh",
                    "parent": "b_hip",
                    "x": 2,
                    "y": 24,
                    "rotation": -176,
                    "length": 116,
                },
                {
                    "id": "b_lf_s",
                    "name": "leg_f_shin",
                    "parent": "b_lf_t",
                    "x": 116,
                    "y": 0,
                    "rotation": -10,
                    "length": 116,
                },
                {
                    "id": "b_lf_f",
                    "name": "leg_f_foot",
                    "parent": "b_lf_s",
                    "x": 116,
                    "y": 0,
                    "rotation": 96,
                    "length": 44,
                },
                {
                    "id": "b_lb_t",
                    "name": "leg_b_thigh",
                    "parent": "b_hip",
                    "x": 2,
                    "y": -26,
                    "rotation": -172,
                    "length": 116,
                },
                {
                    "id": "b_lb_s",
                    "name": "leg_b_shin",
                    "parent": "b_lb_t",
                    "x": 116,
                    "y": 0,
                    "rotation": -12,
                    "length": 116,
                },
                {
                    "id": "b_lb_f",
                    "name": "leg_b_foot",
                    "parent": "b_lb_s",
                    "x": 116,
                    "y": 0,
                    "rotation": 94,
                    "length": 44,
                },
                {
                    "id": "b_ik_f",
                    "name": "ik_foot_f",
                    "parent": "b_root",
                    "x": -30,
                    "y": 18,
                    "rotation": 0,
                    "length": 28,
                },
                {
                    "id": "b_ik_b",
                    "name": "ik_foot_b",
                    "parent": "b_root",
                    "x": 34,
                    "y": 18,
                    "rotation": 0,
                    "length": 28,
                },
            ],
            "ik": [
                {
                    "id": "ik_f",
                    "name": "ik_leg_front",
                    "bones": ["b_lf_t", "b_lf_s"],
                    "target": "b_ik_f",
                },
                {
                    "id": "ik_b",
                    "name": "ik_leg_back",
                    "bones": ["b_lb_t", "b_lb_s"],
                    "target": "b_ik_b",
                },
            ],
        },
        "animations": [],
    }


def test_zero_drift_gait_achieves_zero_drift_and_zero_clamps() -> None:
    doc = _sample_obone_doc()
    req = OpenBoneGaitRequest(mode="run", frames=16, fps=16, stride_world_units=420.0)
    result = generate_zero_drift_gait(doc, req)

    assert result.report.max_foot_drift_px == 0.0
    assert result.report.ik_clamps == 0
    assert result.report.max_reach_ratio < 0.995
    assert result.report.frames == 16
    assert len(result.planted_per_frame) == 16
    assert len(result.report.planted_runs["ik_leg_front"]) >= 4
    assert len(result.report.planted_runs["ik_leg_back"]) >= 4


def test_gait_opposing_leg_phase_symmetry_and_reach_clamp_protection() -> None:
    doc = _sample_obone_doc()
    # Even if user asks for an impossibly huge stride (750u), reachability solver prevents clamps!
    req = OpenBoneGaitRequest(mode="run", frames=16, fps=16, stride_world_units=750.0)
    result = generate_zero_drift_gait(doc, req)

    assert result.report.ik_clamps == 0
    assert result.report.stride_world_units < 750.0
    assert result.report.max_foot_drift_px == 0.0

    # Frame 0 front foot should match frame 8 back foot (phase + 0.5 symmetry)
    f0_x, f0_y = result.ankle_world_xy_per_frame[0][0]
    b8_x, b8_y = result.ankle_world_xy_per_frame[8][1]
    assert abs(f0_x - b8_x) < 1e-3
    assert abs(f0_y - b8_y) < 1e-3

    upsert_animation_in_doc(doc, result.animation)
    assert len(doc["animations"]) == 1
    assert doc["animations"][0]["name"] == "run"


def test_render_travel_verification_strip_writes_valid_png(tmp_path: Path) -> None:
    doc = _sample_obone_doc()
    result = generate_zero_drift_gait(doc, OpenBoneGaitRequest(mode="walk", frames=8, fps=12))
    frames = [Image.new("RGBA", (120, 120), (0, 0, 0, 0)) for _ in range(8)]
    out_path = tmp_path / "travel.png"

    render_travel_verification_strip(
        frames,
        stride_px=result.report.stride_world_units,
        planted_per_frame=result.planted_per_frame,
        ankle_xy_per_frame=result.ankle_world_xy_per_frame,
        doc_width=800,
        doc_height=600,
        origin_x=400,
        origin_y=60,
        out_path=out_path,
    )
    assert out_path.is_file()
    with Image.open(out_path) as img:
        assert img.width > 120
        assert img.height == 168
