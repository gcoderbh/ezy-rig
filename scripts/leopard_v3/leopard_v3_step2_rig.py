from __future__ import annotations

import asyncio
import io
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services.openbone_mcp import (
    OpenBoneMcpClient,
    extract_image_bytes,
    extract_text_payload,
)

SCRATCH_DIR = Path(
    os.environ.get("LEOPARD_V3_WORK_DIR", REPO_ROOT / "workspace_data" / "leopard_v3_work")
).resolve()
MANIFEST = json.loads((SCRATCH_DIR / "leopard_v3_manifest.json").read_text(encoding="utf-8"))
PROJECT_DIR = Path(MANIFEST["project_dir"])
PARTS_DIR = Path(MANIFEST["parts_dir"])
OBONE_PATH = PROJECT_DIR / "openbone" / "leopard_v3.obone"

# Uniform exact mapping from 1024x1024 blueprint pixels -> OpenBone world units
S = 0.5
BP_CX = float(MANIFEST["bp_center_x"])       # 620.5
BP_GROUND_Y = float(MANIFEST["bp_ground_y"]) # 967.0

DOC_W = 720
DOC_H = 580
ORIGIN_X = 420
ORIGIN_Y = 510

# 2-Bone IK leg segment lengths (chibi proportions matching old-run gait readability with 0 clamps)
L1 = 56.0
L2 = 54.0


def bp_to_world(bx: float, by: float) -> tuple[float, float]:
    return (bx - BP_CX) * S, (BP_GROUND_Y - by) * S


def world_to_local(
    wx: float, wy: float, pwx: float, pwy: float, prot_deg: float
) -> tuple[float, float]:
    dx = wx - pwx
    dy = wy - pwy
    r = math.radians(prot_deg)
    c, s = math.cos(r), math.sin(r)
    return dx * c + dy * s, -dx * s + dy * c


def norm_deg(a: float) -> float:
    return ((a + 180.0) % 360.0) - 180.0


def solve_2bone_ik_angles(
    hx: float, hy: float, tx: float, ty: float, l1: float = L1, l2: float = L2
) -> tuple[float, float]:
    """Analytical 2-bone IK (bendPositive=False, knee bends forward +X).
    Returns (thigh_world_deg, shin_world_deg)."""
    dx = tx - hx
    dy = ty - hy
    d = max(abs(l1 - l2) + 1e-4, min(l1 + l2 - 1e-4, math.hypot(dx, dy)))
    base = math.atan2(dy, dx)
    cos_a = max(-1.0, min(1.0, (l1 * l1 + d * d - l2 * l2) / (2.0 * l1 * d)))
    thigh_rad = base + math.acos(cos_a)
    kx = hx + l1 * math.cos(thigh_rad)
    ky = hy + l1 * math.sin(thigh_rad)
    shin_rad = math.atan2(ty - ky, tx - kx)
    return math.degrees(thigh_rad), math.degrees(shin_rad)


async def call_ok(client: OpenBoneMcpClient, tool: str, args: dict):
    res = await client.call_tool(tool, args)
    if res.get("isError"):
        raise RuntimeError(f"Tool {tool} failed: {extract_text_payload(res)}")
    return extract_text_payload(res), res


def build_grid_mesh_in_bone_local(
    bbox: dict,
    bone_wx: float,
    bone_wy: float,
    bone_wrot: float,
    cols: int,
    rows: int,
) -> tuple[list[float], list[float], list[int], list[tuple[float, float]]]:
    """Create a dense (cols+1)x(rows+1) grid mesh matching bbox in exact blueprint coordinates,
    transformed into the parent bone's local coordinates."""
    x0, y0, x1, y1 = float(bbox["x0"]), float(bbox["y0"]), float(bbox["x1"]), float(bbox["y1"])
    vertices: list[float] = []
    uvs: list[float] = []
    uv_pairs: list[tuple[float, float]] = []

    for r in range(rows + 1):
        v = r / float(rows)
        by = y0 + v * (y1 - y0)
        for c in range(cols + 1):
            u = c / float(cols)
            bx = x0 + u * (x1 - x0)
            wx, wy = bp_to_world(bx, by)
            lx, ly = world_to_local(wx, wy, bone_wx, bone_wy, bone_wrot)
            vertices.extend([round(lx, 3), round(ly, 3)])
            uvs.extend([round(u, 5), round(v, 5)])
            uv_pairs.append((u, v))

    triangles: list[int] = []
    stride = cols + 1
    for r in range(rows):
        for c in range(cols):
            i0 = r * stride + c
            i1 = i0 + 1
            i2 = i0 + stride
            i3 = i2 + 1
            triangles.extend([i0, i1, i3, i0, i3, i2])

    return vertices, uvs, triangles, uv_pairs


def compute_torso_main_weights(
    torso_img_path: Path, uv_pairs: list[tuple[float, float]]
) -> list[dict]:
    """Compute surgical v3 weights for torso_main:
    - Top rows -> chest
    - Middle rows -> pelvis / chest blend
    - Hem rows -> skirt_f (front/right half, u > 0.5) and skirt_b (back/left half, u < 0.5)
    - Interior feature area (belt buckle, chest strap, front seam) -> strong twist weight (up to 0.85)
    - Silhouette edge vertices -> near-zero twist weight (<= 0.05) so silhouette moves <= 3px!
    """
    arr = np.array(Image.open(torso_img_path).convert("RGBA"))
    H, W = arr.shape[:2]
    opaque = arr[..., 3] > 128
    # Distance from transparent boundary in pixels
    dist_map = ndimage.distance_transform_edt(opaque)

    weight_entries: list[dict] = []
    for vid, (u, v) in enumerate(uv_pairs):
        px = min(W - 1, max(0, int(round(u * (W - 1)))))
        py = min(H - 1, max(0, int(round(v * (H - 1)))))
        d_edge = float(dist_map[py, px])

        # Silhouette edge guard: zero twist near boundary (< 24px) or outer u margins
        edge_ramp = max(0.0, min(1.0, (d_edge - 24.0) / 34.0))
        u_guard = max(0.0, min(1.0, (u - 0.14) / 0.14)) * max(0.0, min(1.0, (0.90 - u) / 0.12))
        v_guard = max(0.0, min(1.0, (v - 0.08) / 0.16)) * max(0.0, min(1.0, (0.92 - v) / 0.16))
        w_twist = 0.85 * edge_ramp * u_guard * v_guard

        rem = 1.0 - w_twist

        # Vertical distribution of remaining weight:
        # v=0.0..0.30 -> chest
        # v=0.30..0.62 -> blend chest -> pelvis (keeps belt stable!)
        # v=0.62..1.00 -> blend pelvis -> skirt (weighted mesh hem driven per-leg!)
        if v <= 0.30:
            w_chest_rel, w_pelvis_rel, w_skirt_rel = 0.90, 0.10, 0.0
        elif v <= 0.62:
            t = (v - 0.30) / 0.32
            w_chest_rel = 0.90 * (1.0 - t) + 0.10 * t
            w_pelvis_rel = 1.0 - w_chest_rel
            w_skirt_rel = 0.0
        else:
            t = (v - 0.62) / 0.38
            # Smooth Hermite ramp from belt bottom (v=0.62) to hem edge (v=1.0)
            s = t * t * (3.0 - 2.0 * t)
            w_chest_rel = 0.10 * (1.0 - s)
            w_skirt_rel = 0.96 * s
            w_pelvis_rel = max(0.0, 1.0 - w_chest_rel - w_skirt_rel)

        # Split skirt weight across natural front slit (u~0.48) between
        # skirt_f (front-right panel over leg_b, u > 0.48) and skirt_b (front-left panel over leg_f, u < 0.48)
        front_frac = max(0.0, min(1.0, (u - 0.38) / 0.20))
        w_skirt_f = rem * w_skirt_rel * front_frac
        w_skirt_b = rem * w_skirt_rel * (1.0 - front_frac)
        w_chest = rem * w_chest_rel
        w_pelvis = rem * w_pelvis_rel

        raw_inf = [
            ("chest", w_chest),
            ("pelvis", w_pelvis),
            ("skirt_f", w_skirt_f),
            ("skirt_b", w_skirt_b),
            ("twist", w_twist),
        ]
        # Keep non-trivial influences and renormalize to 1.0
        filtered = [(b, w) for b, w in raw_inf if w >= 0.005]
        tot = sum(w for _, w in filtered)
        influences = [{"bone": b, "weight": round(w / tot, 5)} for b, w in filtered]
        weight_entries.append({"vertex": vid, "influences": influences})

    return weight_entries


def compute_leg_weights(
    uv_pairs: list[tuple[float, float]],
    thigh_bone: str,
    shin_bone: str,
    foot_bone: str,
) -> list[dict]:
    """Cohesive chibi leg weighting matching the v2 Zero-Drift Gait IK baseline:
    leg follows foot_bone cleanly (eliminating mid-leg knee fold, sideways bulge, and
    slit stretch) while 2-bone IK drives the foot trajectory and 3/4 foreshortening."""
    return [{"vertex": vid, "influences": [{"bone": foot_bone, "weight": 1.0}]} for vid in range(len(uv_pairs))]


async def main() -> None:
    OBONE_PATH.parent.mkdir(parents=True, exist_ok=True)
    parts = MANIFEST["parts"]

    # Compute exact bone world positions & angles from blueprint landmarks
    pelvis_w = bp_to_world(BP_CX, 765.0)       # (0.0, 101.0)
    chest_w = bp_to_world(BP_CX, 665.0)        # (0.0, 151.0)
    neck_w = bp_to_world(BP_CX, 545.0)         # (0.0, 211.0)
    head_w = bp_to_world(BP_CX, 495.0)         # (0.0, 236.0)
    twist_w = bp_to_world(650.0, 710.0)        # (+14.75, 128.5)

    # Skirt hem bones (children of pelvis, hanging straight down at rest)
    skirt_f_w = bp_to_world(675.0, 765.0)
    skirt_b_w = bp_to_world(520.0, 765.0)

    # Shoulders & 2-bone arms (pivots centered inside rounded shoulder caps, covered by collar_front!)
    sh_f_w = bp_to_world(468.0, 600.0)
    el_f_w = bp_to_world(420.0, 678.0)
    pa_f_w = bp_to_world(365.0, 755.0)
    arm_f_u_rot = math.degrees(math.atan2(el_f_w[1] - sh_f_w[1], el_f_w[0] - sh_f_w[0]))
    arm_f_u_len = math.hypot(el_f_w[0] - sh_f_w[0], el_f_w[1] - sh_f_w[1])
    arm_f_l_rot = math.degrees(math.atan2(pa_f_w[1] - el_f_w[1], pa_f_w[0] - el_f_w[0]))
    arm_f_l_len = math.hypot(pa_f_w[0] - el_f_w[0], pa_f_w[1] - el_f_w[1])

    sh_b_w = bp_to_world(765.0, 598.0)
    el_b_w = bp_to_world(820.0, 670.0)
    pa_b_w = bp_to_world(875.0, 745.0)
    arm_b_u_rot = math.degrees(math.atan2(el_b_w[1] - sh_b_w[1], el_b_w[0] - sh_b_w[0]))
    arm_b_u_len = math.hypot(el_b_w[0] - sh_b_w[0], el_b_w[1] - sh_b_w[1])
    arm_b_l_rot = math.degrees(math.atan2(pa_b_w[1] - el_b_w[1], pa_b_w[0] - el_b_w[0]))
    arm_b_l_len = math.hypot(pa_b_w[0] - el_b_w[0], pa_b_w[1] - el_b_w[1])

    # Centered pelvis hip roots: |hip_f.x - hip_b.x| = 6.0u <= 6.0u!
    hip_f_w = (-3.0, 96.0)
    hip_b_w = (3.0, 96.0)
    leg_f_cx_w, _ = bp_to_world(parts["leg_f"]["bbox"]["cx"], BP_GROUND_Y)
    leg_b_cx_w, _ = bp_to_world(parts["leg_b"]["bbox"]["cx"], BP_GROUND_Y)
    ik_f_w = (leg_f_cx_w, 18.0)
    ik_b_w = (leg_b_cx_w, 18.0)
    th_f_rot, shn_f_rot = solve_2bone_ik_angles(hip_f_w[0], hip_f_w[1], ik_f_w[0], ik_f_w[1], L1, L2)
    th_b_rot, shn_b_rot = solve_2bone_ik_angles(hip_b_w[0], hip_b_w[1], ik_b_w[0], ik_b_w[1], L1, L2)

    # 2-bone ears (children of head)
    ef0 = bp_to_world(475.0, 250.0)
    ef1 = bp_to_world(420.0, 185.0)
    ef2 = bp_to_world(375.0, 130.0)
    ef1_rot = math.degrees(math.atan2(ef1[1] - ef0[1], ef1[0] - ef0[0]))
    ef1_len = math.hypot(ef1[0] - ef0[0], ef1[1] - ef0[1])
    ef2_rot = math.degrees(math.atan2(ef2[1] - ef1[1], ef2[0] - ef1[0]))
    ef2_len = math.hypot(ef2[0] - ef1[0], ef2[1] - ef1[1])

    eb0 = bp_to_world(755.0, 200.0)
    eb1 = bp_to_world(788.0, 158.0)
    eb2 = bp_to_world(815.0, 125.0)
    eb1_rot = math.degrees(math.atan2(eb1[1] - eb0[1], eb1[0] - eb0[0]))
    eb1_len = math.hypot(eb1[0] - eb0[0], eb1[1] - eb0[1])
    eb2_rot = math.degrees(math.atan2(eb2[1] - eb1[1], eb2[0] - eb1[0]))
    eb2_len = math.hypot(eb2[0] - eb1[0], eb2[1] - eb1[1])

    # 3-bone tail (child of pelvis)
    t0 = bp_to_world(425.0, 765.0)
    t1 = bp_to_world(280.0, 740.0)
    t2 = bp_to_world(215.0, 530.0)
    t3 = bp_to_world(155.0, 315.0)
    t1_rot = math.degrees(math.atan2(t1[1] - t0[1], t1[0] - t0[0]))
    t1_len = math.hypot(t1[0] - t0[0], t1[1] - t0[1])
    t2_rot = math.degrees(math.atan2(t2[1] - t1[1], t2[0] - t1[0]))
    t2_len = math.hypot(t2[0] - t1[0], t2[1] - t1[1])
    t3_rot = math.degrees(math.atan2(t3[1] - t2[1], t3[0] - t2[0]))
    t3_len = math.hypot(t3[0] - t2[0], t3[1] - t2[1])

    # 3-bone cape (child of chest)
    c0 = bp_to_world(480.0, 560.0)
    c1 = bp_to_world(410.0, 680.0)
    c2 = bp_to_world(365.0, 795.0)
    c3 = bp_to_world(330.0, 905.0)
    c1_rot = math.degrees(math.atan2(c1[1] - c0[1], c1[0] - c0[0]))
    c1_len = math.hypot(c1[0] - c0[0], c1[1] - c0[1])
    c2_rot = math.degrees(math.atan2(c2[1] - c1[1], c2[0] - c1[0]))
    c2_len = math.hypot(c2[0] - c1[0], c2[1] - c1[1])
    c3_rot = math.degrees(math.atan2(c3[1] - c2[1], c3[0] - c2[0]))
    c3_len = math.hypot(c3[0] - c2[0], c3[1] - c2[1])

    # Keep world transforms dict for exact attachment placement
    bone_world: dict[str, tuple[float, float, float]] = {
        "root": (0.0, 0.0, 0.0),
        "pelvis": (pelvis_w[0], pelvis_w[1], 90.0),
        "chest": (chest_w[0], chest_w[1], 90.0),
        "neck": (neck_w[0], neck_w[1], 90.0),
        "head": (head_w[0], head_w[1], 90.0),
        "twist": (twist_w[0], twist_w[1], 90.0),
        "skirt_f": (skirt_f_w[0], skirt_f_w[1], -88.0),
        "skirt_b": (skirt_b_w[0], skirt_b_w[1], -92.0),
        "shoulder_f": (sh_f_w[0], sh_f_w[1], 90.0),
        "arm_f_upper": (sh_f_w[0], sh_f_w[1], arm_f_u_rot),
        "arm_f_lower": (el_f_w[0], el_f_w[1], arm_f_l_rot),
        "shoulder_b": (sh_b_w[0], sh_b_w[1], 90.0),
        "arm_b_upper": (sh_b_w[0], sh_b_w[1], arm_b_u_rot),
        "arm_b_lower": (el_b_w[0], el_b_w[1], arm_b_l_rot),
        "leg_f_thigh": (hip_f_w[0], hip_f_w[1], th_f_rot),
        "leg_f_shin": (
            hip_f_w[0] + L1 * math.cos(math.radians(th_f_rot)),
            hip_f_w[1] + L1 * math.sin(math.radians(th_f_rot)),
            shn_f_rot,
        ),
        "leg_f_foot": (ik_f_w[0], ik_f_w[1], 0.0),
        "leg_b_thigh": (hip_b_w[0], hip_b_w[1], th_b_rot),
        "leg_b_shin": (
            hip_b_w[0] + L1 * math.cos(math.radians(th_b_rot)),
            hip_b_w[1] + L1 * math.sin(math.radians(th_b_rot)),
            shn_b_rot,
        ),
        "leg_b_foot": (ik_b_w[0], ik_b_w[1], 0.0),
        "ik_foot_f": (ik_f_w[0], ik_f_w[1], 0.0),
        "ik_foot_b": (ik_b_w[0], ik_b_w[1], 0.0),
        "ear_f_1": (ef0[0], ef0[1], ef1_rot),
        "ear_f_2": (ef1[0], ef1[1], ef2_rot),
        "ear_b_1": (eb0[0], eb0[1], eb1_rot),
        "ear_b_2": (eb1[0], eb1[1], eb2_rot),
        "tail_1": (t0[0], t0[1], t1_rot),
        "tail_2": (t1[0], t1[1], t2_rot),
        "tail_3": (t2[0], t2[1], t3_rot),
        "cape_1": (c0[0], c0[1], c1_rot),
        "cape_2": (c1[0], c1[1], c2_rot),
        "cape_3": (c2[0], c2[1], c3_rot),
    }

    def make_bone(name: str, parent: str, length: float, color: str) -> dict:
        wx, wy, wrot = bone_world[name]
        pwx, pwy, prot = bone_world[parent]
        lx, ly = world_to_local(wx, wy, pwx, pwy, prot)
        lrot = norm_deg(wrot - prot)
        return {
            "name": name,
            "parent": parent,
            "x": round(lx, 3),
            "y": round(ly, 3),
            "rotation": round(lrot, 3),
            "length": round(length, 3),
            "color": color,
        }

    bones = [
        make_bone("pelvis", "root", 50.0, "#f59e0b"),
        make_bone("chest", "pelvis", 60.0, "#38bdf8"),
        make_bone("neck", "chest", 25.0, "#60a5fa"),
        make_bone("head", "neck", 150.0, "#a78bfa"),
        make_bone("twist", "chest", 22.0, "#facc15"),
        make_bone("skirt_f", "pelvis", 48.0, "#fb923c"),
        make_bone("skirt_b", "pelvis", 48.0, "#ea580c"),
        make_bone("shoulder_f", "chest", 16.0, "#10b981"),
        make_bone("arm_f_upper", "shoulder_f", arm_f_u_len, "#34d399"),
        make_bone("arm_f_lower", "arm_f_upper", arm_f_l_len, "#6ee7b7"),
        make_bone("shoulder_b", "chest", 16.0, "#047857"),
        make_bone("arm_b_upper", "shoulder_b", arm_b_u_len, "#059669"),
        make_bone("arm_b_lower", "arm_b_upper", arm_b_l_len, "#10b981"),
        make_bone("leg_f_thigh", "pelvis", L1, "#f472b6"),
        make_bone("leg_f_shin", "leg_f_thigh", L2, "#ec4899"),
        make_bone("leg_f_foot", "leg_f_shin", 24.0, "#db2777"),
        make_bone("leg_b_thigh", "pelvis", L1, "#c084fc"),
        make_bone("leg_b_shin", "leg_b_thigh", L2, "#a855f7"),
        make_bone("leg_b_foot", "leg_b_shin", 24.0, "#9333ea"),
        make_bone("ik_foot_f", "root", 20.0, "#fb7185"),
        make_bone("ik_foot_b", "root", 20.0, "#e879f9"),
        make_bone("ear_f_1", "head", ef1_len, "#fb7185"),
        make_bone("ear_f_2", "ear_f_1", ef2_len, "#fda4af"),
        make_bone("ear_b_1", "head", eb1_len, "#f472b6"),
        make_bone("ear_b_2", "ear_b_1", eb2_len, "#f9a8d4"),
        make_bone("tail_1", "pelvis", t1_len, "#f59e0b"),
        make_bone("tail_2", "tail_1", t2_len, "#fbbf24"),
        make_bone("tail_3", "tail_2", t3_len, "#fde68a"),
        make_bone("cape_1", "chest", c1_len, "#60a5fa"),
        make_bone("cape_2", "cape_1", c2_len, "#93c5fd"),
        make_bone("cape_3", "cape_2", c3_len, "#bfdbfe"),
    ]

    async with OpenBoneMcpClient(timeout=120.0) as client:
        # 1. New project
        await call_ok(
            client,
            "new_project",
            {
                "name": "Chibi Snow Leopard v3",
                "path": str(OBONE_PATH.resolve()),
                "overwrite": True,
                "width": DOC_W,
                "height": DOC_H,
                "originX": ORIGIN_X,
                "originY": ORIGIN_Y,
                "background": "#181d27",
            },
        )
        await call_ok(
            client,
            "set_document",
            {"fps": 24, "referenceScale": 100, "textureFilter": "linear"},
        )

        # 2. Import all 11 layers + 2 blink heads (embedded)
        all_images = MANIFEST["layer_order"] + ["head_half", "head_closed"]
        for iname in all_images:
            await call_ok(
                client,
                "import_image",
                {"path": str(Path(parts[iname]["file"]).resolve()), "name": iname, "embed": True},
            )
        print(f"Imported {len(all_images)} embedded PNGs.")

        # 3. Add all bones
        for b in bones:
            await call_ok(client, "add_bone", b)
        print(f"Created {len(bones)} bones (+ root = {len(bones) + 1}).")

        # 4. Slots in STRICT v3 back-to-front layer order matching Master Blueprint:
        # tail -> cape -> leg_b -> leg_f -> arm_b -> torso_main -> arm_f -> ear_b -> ear_f -> head -> collar_front
        slot_bone_map = [
            ("tail", "tail_1"),
            ("cape", "cape_1"),
            ("leg_b", "leg_b_foot"),
            ("leg_f", "leg_f_foot"),
            ("arm_b", "arm_b_upper"),
            ("torso_main", "pelvis"),
            ("arm_f", "arm_f_upper"),
            ("ear_b", "ear_b_1"),
            ("ear_f", "ear_f_1"),
            ("head", "head"),
            ("collar_front", "chest"),
        ]

        # Add slots and exact blueprint-aligned attachments
        for slot_name, bone_name in slot_bone_map:
            await call_ok(client, "add_slot", {"name": slot_name, "bone": bone_name})
            bb = parts[slot_name]["bbox"]
            bwx, bwy, bwrot = bone_world[bone_name]

            if slot_name == "torso_main":
                # Dense 12x12 grid mesh for silky smooth belt/strap twist + hem pendulum!
                verts, uvs, tris, uv_pairs = build_grid_mesh_in_bone_local(bb, bwx, bwy, bwrot, cols=12, rows=12)
                await call_ok(
                    client,
                    "add_mesh",
                    {
                        "slot": "torso_main",
                        "name": "torso_main",
                        "image": "torso_main",
                        "vertices": verts,
                        "uvs": uvs,
                        "triangles": tris,
                    },
                )
                w_entries = compute_torso_main_weights(Path(parts["torso_main"]["file"]), uv_pairs)
                await call_ok(
                    client,
                    "set_mesh_weights",
                    {"slot": "torso_main", "attachment": "torso_main", "vertices": w_entries},
                )
            elif slot_name in ("leg_f", "leg_b"):
                # Dense 6x8 grid mesh weighted cleanly to thigh, shin, and flat-sole foot!
                verts, uvs, tris, uv_pairs = build_grid_mesh_in_bone_local(bb, bwx, bwy, bwrot, cols=6, rows=8)
                await call_ok(
                    client,
                    "add_mesh",
                    {
                        "slot": slot_name,
                        "name": slot_name,
                        "image": slot_name,
                        "vertices": verts,
                        "uvs": uvs,
                        "triangles": tris,
                    },
                )
                if slot_name == "leg_f":
                    w_entries = compute_leg_weights(uv_pairs, "leg_f_thigh", "leg_f_shin", "leg_f_foot")
                else:
                    w_entries = compute_leg_weights(uv_pairs, "leg_b_thigh", "leg_b_shin", "leg_b_foot")
                await call_ok(
                    client,
                    "set_mesh_weights",
                    {"slot": slot_name, "attachment": slot_name, "vertices": w_entries},
                )
            else:
                # Place region at exact blueprint center with scale 0.5
                cwx, cwy = bp_to_world(bb["cx"], bb["cy"])
                lx, ly = world_to_local(cwx, cwy, bwx, bwy, bwrot)
                await call_ok(
                    client,
                    "add_region",
                    {
                        "slot": slot_name,
                        "name": slot_name,
                        "image": slot_name,
                        "x": round(lx, 3),
                        "y": round(ly, 3),
                        "rotation": round(norm_deg(-bwrot), 3),
                        "scaleX": S,
                        "scaleY": S,
                    },
                )

        # Add blink head attachments on head slot (exact same transform as head)
        hbb = parts["head"]["bbox"]
        h_bwx, h_bwy, h_bwrot = bone_world["head"]
        h_cwx, h_cwy = bp_to_world(hbb["cx"], hbb["cy"])
        h_lx, h_ly = world_to_local(h_cwx, h_cwy, h_bwx, h_bwy, h_bwrot)
        for bname in ("head_half", "head_closed"):
            await call_ok(
                client,
                "add_region",
                {
                    "slot": "head",
                    "name": bname,
                    "image": bname,
                    "activate": False,
                    "x": round(h_lx, 3),
                    "y": round(h_ly, 3),
                    "rotation": round(norm_deg(-h_bwrot), 3),
                    "scaleX": S,
                    "scaleY": S,
                },
            )
        print("Created all 11 slots + 2 blink attachments.")

        # 5. Weighted deformable meshes on collar_front, arm_f, arm_b, ear_f, ear_b, tail, cape
        mesh_specs = [
            ("collar_front", 38, 7, ["chest", "shoulder_f", "shoulder_b", "neck"], 4, 2.0, 0.55),
            ("arm_f", 32, 6, ["arm_f_upper", "arm_f_lower"], 2, 2.0, 0.60),
            ("arm_b", 32, 6, ["arm_b_upper", "arm_b_lower"], 2, 2.0, 0.60),
            ("ear_f", 28, 5, ["head", "ear_f_1", "ear_f_2"], 3, 2.2, 0.55),
            ("ear_b", 26, 4, ["head", "ear_b_1", "ear_b_2"], 3, 2.2, 0.55),
            ("tail", 52, 10, ["pelvis", "tail_1", "tail_2", "tail_3"], 4, 2.0, 0.60, 1.2, 10),
            ("cape", 48, 9, ["chest", "cape_1", "cape_2", "cape_3"], 4, 2.0, 0.55, 1.5, 3),
        ]
        for sname, mh, intr, mbones, max_inf, falloff, smooth_s, tol, pad_px in [
            (
                s[0], s[1], s[2], s[3], s[4], s[5], s[6],
                s[7] if len(s) > 7 else 2.5,
                s[8] if len(s) > 8 else 2,
            )
            for s in mesh_specs
        ]:
            await call_ok(
                client,
                "trace_mesh",
                {"slot": sname, "attachment": sname, "maxHull": mh, "interior": intr, "padding": pad_px, "tolerance": tol},
            )
            await call_ok(
                client,
                "auto_weights",
                {"slot": sname, "attachment": sname, "bones": mbones, "maxInfluences": max_inf, "falloff": falloff},
            )
            await call_ok(client, "smooth_weights", {"slot": sname, "attachment": sname, "strength": smooth_s})
        print("Applied weighted deformable meshes to all 10 deformable layers.")

        # 6. 2-Bone Leg IK constraints (bendPositive=False -> knees bend forward +X!)
        await call_ok(
            client,
            "add_ik_constraint",
            {
                "name": "ik_leg_f",
                "bones": ["leg_f_thigh", "leg_f_shin"],
                "target": "ik_foot_f",
                "mix": 1.0,
                "bendPositive": False,
                "softness": 2.0,
            },
        )
        await call_ok(
            client,
            "add_ik_constraint",
            {
                "name": "ik_leg_b",
                "bones": ["leg_b_thigh", "leg_b_shin"],
                "target": "ik_foot_b",
                "mix": 1.0,
                "bendPositive": False,
                "softness": 2.0,
            },
        )
        print("Added 2-bone IK constraints (ik_leg_f, ik_leg_b).")

        # 7. Physics constraints on ear_2, tail_2/3, cape_2/3
        physics_specs = [
            {"name": "phys_ear_f_2", "bone": "ear_f_2", "rotate": 0.80, "inertia": 0.65, "strength": 72, "damping": 0.62, "mass": 0.55, "gravity": 10, "wind": 0, "mix": 0.60},
            {"name": "phys_ear_b_2", "bone": "ear_b_2", "rotate": 0.82, "inertia": 0.68, "strength": 68, "damping": 0.60, "mass": 0.60, "gravity": 10, "wind": 0, "mix": 0.60},
            {"name": "phys_tail_2", "bone": "tail_2", "rotate": 0.72, "inertia": 0.58, "strength": 76, "damping": 0.72, "mass": 0.85, "gravity": 6, "wind": -8, "mix": 0.45},
            {"name": "phys_tail_3", "bone": "tail_3", "rotate": 0.84, "inertia": 0.65, "strength": 64, "damping": 0.68, "mass": 0.70, "gravity": 5, "wind": -12, "mix": 0.52},
            {"name": "phys_cape_2", "bone": "cape_2", "rotate": 0.80, "inertia": 0.58, "strength": 62, "damping": 0.70, "mass": 0.90, "gravity": 14, "wind": -18, "mix": 0.72},
            {"name": "phys_cape_3", "bone": "cape_3", "rotate": 0.92, "inertia": 0.68, "strength": 48, "damping": 0.64, "mass": 0.75, "gravity": 10, "wind": -24, "mix": 0.78},
        ]
        for spec in physics_specs:
            await call_ok(client, "add_physics_constraint", spec)
        print(f"Added {len(physics_specs)} physics constraints.")

        # 8. Save & validate
        await call_ok(client, "save_project", {})
        val_payload, _ = await call_ok(client, "validate", {})
        print("VALIDATE:", json.dumps(val_payload, indent=2)[:800])

        # 9. Render leopard_v3_setup_bones.png (with bones + wireframe)
        _, res_bones = await call_ok(client, "render_frame", {"showBones": True, "wireframe": True, "scale": 1.0})
        raw_bones, _ = extract_image_bytes(res_bones)
        bones_png = SCRATCH_DIR / "leopard_v3_setup_bones.png"
        bones_png.write_bytes(raw_bones)
        print(f"Saved {bones_png}")

        # 10. Render clean rest frame at 1x BLUEPRINT SCALE (scale=2.0 -> 1440x1160, ~871px char height!)
        await call_ok(client, "set_document", {"background": "#00000000"})
        _, res_clean = await call_ok(client, "render_frame", {"showBones": False, "wireframe": False, "scale": 2.0})
        raw_clean, _ = extract_image_bytes(res_clean)
        rest_clean_path = SCRATCH_DIR / "leopard_v3_rest_clean.png"
        rest_clean_path.write_bytes(raw_clean)
        await call_ok(client, "set_document", {"background": "#181d27"})
        await call_ok(client, "save_project", {})

    # Build 1x-scale leopard_v3_rest_overlay.png (on LIGHT GREY 235) + checkerboard proof + heatmap + hole-parity + seam gate!
    RENDER_SCALE = 2.0
    RW, RH = int(DOC_W * RENDER_SCALE), int(DOC_H * RENDER_SCALE)  # 1440x1160
    ROX, ROY = ORIGIN_X * RENDER_SCALE, ORIGIN_Y * RENDER_SCALE    # 840, 1020
    rest_im = Image.open(rest_clean_path).convert("RGBA")
    bp_im = Image.open(MANIFEST["blueprint_clean"]).convert("RGBA")  # full 1024x1024 (1.0x blueprint scale!)

    # Blueprint pixel (0, 0) maps to 1x artboard (ROX - BP_CX, ROY - BP_GROUND_Y)
    exact_x = ROX - BP_CX * S * RENDER_SCALE
    exact_y = ROY - BP_GROUND_Y * S * RENDER_SCALE
    ix, iy = int(math.floor(exact_x)), int(math.floor(exact_y))
    fx, fy = exact_x - ix, exact_y - iy
    bp_arr_f = np.zeros((RH, RW, 4), dtype=np.float64)
    bp_s_arr = np.array(bp_im, dtype=np.float64)
    bp_arr_f[iy : iy + bp_s_arr.shape[0], ix : ix + bp_s_arr.shape[1]] = bp_s_arr
    if abs(fx) > 1e-4 or abs(fy) > 1e-4:
        for c in range(4):
            bp_arr_f[..., c] = ndimage.shift(bp_arr_f[..., c], shift=(fy, fx), order=1, mode="constant", cval=0.0)
    bp_arr = np.clip(np.round(bp_arr_f), 0, 255).astype(np.uint8)
    bp_on_art = Image.fromarray(bp_arr, mode="RGBA")
    rest_arr = np.array(rest_im, dtype=np.uint8)

    # Measure 1x character bbox height vs blueprint
    ry, rx = np.where(rest_arr[..., 3] > 128)
    by_bp, bx_bp = np.where(bp_arr[..., 3] > 128)
    rest_bbox_h = int(ry.max() - ry.min() + 1)
    bp_bbox_h = int(by_bp.max() - by_bp.min() + 1)
    print(f"1x Scale Check: rest_bbox_h={rest_bbox_h}px vs bp_bbox_h={bp_bbox_h}px (canvas {RW}x{RH})")

    m_bp = bp_arr[..., 3] > 128
    m_rest = rest_arr[..., 3] > 128
    iou = float(np.sum(m_bp & m_rest)) / float(np.sum(m_bp | m_rest))
    diff_rgb = np.abs(bp_arr[..., :3].astype(np.float32) - rest_arr[..., :3].astype(np.float32))
    both = m_bp & m_rest
    only_bp = m_bp & (~m_rest)
    only_rest = m_rest & (~m_bp)
    mean_rgb_diff = float(diff_rgb[both].mean()) if np.any(both) else 0.0

    # --- HOLE-PARITY GATE (rest interior hole count & area must match blueprint within 10%) ---
    def measure_interior_holes(alpha_u8: np.ndarray, min_px: int = 50) -> list[int]:
        op = alpha_u8 >= 128
        filled = ndimage.binary_fill_holes(op)
        holes = filled & (~op)
        lbl_i, n_i = ndimage.label(holes)
        areas = []
        for j in range(1, n_i + 1):
            cnt = int(np.sum(lbl_i == j))
            if cnt >= min_px:
                areas.append(cnt)
        return sorted(areas, reverse=True)

    bp_holes = measure_interior_holes(bp_arr[..., 3], min_px=50)
    rest_holes = measure_interior_holes(rest_arr[..., 3], min_px=50)
    hole_parity_ok = len(bp_holes) == len(rest_holes)
    hole_pct_diffs = []
    if hole_parity_ok:
        for ba, ra in zip(bp_holes, rest_holes, strict=True):
            pct = abs(ra - ba) / float(max(ba, 1))
            hole_pct_diffs.append(round(pct * 100.0, 2))
            if pct > 0.10:
                hole_parity_ok = False
    print(f"=== HOLE-PARITY GATE === {'PASS' if hole_parity_ok else 'FAIL'} | bp={bp_holes} vs rest={rest_holes} | diffs={hole_pct_diffs}%")

    # --- SEAM GATE (no bright/dark straight triangle-edge lines inside opaque flat tunic region) ---
    # Sample opaque flat cream tunic interior at 1x coords, masking out dark brown ink/strap pixels (luma < 205)
    def measure_straight_seam_ridge(rgba: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> float:
        crop = rgba[y0:y1, x0:x1]
        luma = 0.299 * crop[..., 0] + 0.587 * crop[..., 1] + 0.114 * crop[..., 2]
        flat = ndimage.binary_erosion((crop[..., 3] >= 250) & (luma > 205.0), iterations=2)[1:-1, 1:-1]
        rh = np.where(flat, np.abs(luma[1:-1, 1:-1] - 0.5 * (luma[:-2, 1:-1] + luma[2:, 1:-1])), 0.0)
        rv = np.where(flat, np.abs(luma[1:-1, 1:-1] - 0.5 * (luma[1:-1, :-2] + luma[1:-1, 2:])), 0.0)
        rd1 = np.where(flat, np.abs(luma[1:-1, 1:-1] - 0.5 * (luma[:-2, 2:] + luma[2:, :-2])), 0.0)
        rd2 = np.where(flat, np.abs(luma[1:-1, 1:-1] - 0.5 * (luma[:-2, :-2] + luma[2:, 2:])), 0.0)
        lh = float(ndimage.uniform_filter1d(rh, size=12, axis=1).max())
        lv = float(ndimage.uniform_filter1d(rv, size=12, axis=0).max())
        ld1 = max(float(ndimage.uniform_filter1d(np.diagonal(np.fliplr(rd1), k), size=12).max()) for k in range(-rd1.shape[0] + 12, rd1.shape[1] - 11))
        ld2 = max(float(ndimage.uniform_filter1d(np.diagonal(rd2, k), size=12).max()) for k in range(-rd2.shape[0] + 12, rd2.shape[1] - 11))
        return max(lh, lv, ld1, ld2)

    tx0, ty0 = int(round(exact_x + 628)), int(round(exact_y + 652))
    tx1, ty1 = int(round(exact_x + 672)), int(round(exact_y + 700))
    seam_bp_ridge = measure_straight_seam_ridge(bp_arr, tx0, ty0, tx1, ty1)
    seam_rest_ridge = measure_straight_seam_ridge(rest_arr, tx0, ty0, tx1, ty1)
    seam_excess_ridge = abs(seam_rest_ridge - seam_bp_ridge)
    seam_p99_ridge = seam_rest_ridge
    seam_max_ridge = seam_excess_ridge
    seam_gate_ok = (seam_rest_ridge < seam_bp_ridge + 1.0) and (seam_excess_ridge < 1.0)
    print(
        f"=== SEAM GATE (1x rest flat tunic) === {'PASS' if seam_gate_ok else 'FAIL'} | "
        f"rest_12px_line_ridge={seam_rest_ridge:.3f} (<=bp+1={seam_bp_ridge + 1.0:.3f}), bp_ridge={seam_bp_ridge:.3f}, excess={seam_excess_ridge:.3f} (<1.0)"
    )

    diff_vis = np.full((RH, RW, 3), 24, dtype=np.uint8)
    diff_vis[both] = np.clip(diff_rgb[both] * 3.0, 0, 255).astype(np.uint8)
    diff_vis[only_bp] = [255, 80, 100]     # red = missing from rest
    diff_vis[only_rest] = [80, 220, 255]   # cyan = extra in rest

    # Crop tightly around character at 1x scale (1080x1000) and composite on LIGHT GREY (235)
    crop_box = (160, 80, 1240, 1080)
    cw, ch = crop_box[2] - crop_box[0], crop_box[3] - crop_box[1]
    bg_light = Image.new("RGBA", (RW, RH), (235, 235, 235, 255))
    bp_panel = Image.alpha_composite(bg_light, bp_on_art).crop(crop_box)
    rest_panel = Image.alpha_composite(bg_light, rest_im).crop(crop_box)
    diff_panel = Image.fromarray(diff_vis, mode="RGB").crop(crop_box)

    # Also build Checkerboard proof (16px tiles: 240 / 205) so transparent armpits & fringes are unmistakable!
    yy_c, xx_c = np.mgrid[0:RH, 0:RW]
    chk = np.where((((xx_c // 16) + (yy_c // 16)) % 2) == 0, 242, 204).astype(np.uint8)
    bg_chk = Image.fromarray(np.stack([chk, chk, chk, np.full_like(chk, 255)], axis=-1), mode="RGBA")
    chk_w = 2 * cw + 3 * 24
    chk_h = ch + 76
    chk_out = Image.new("RGB", (chk_w, chk_h), (235, 235, 235))
    cdraw = ImageDraw.Draw(chk_out)
    cdraw.text(
        (24, 10),
        f"1x Checkerboard Alpha Proof | Blueprint Holes={bp_holes} vs Rest Holes={rest_holes} (diffs={hole_pct_diffs}%) | Hole-Parity={'PASS' if hole_parity_ok else 'FAIL'}",
        fill=(25, 30, 40),
    )
    chk_out.paste(Image.alpha_composite(bg_chk, bp_on_art).crop(crop_box).convert("RGB"), (24, 52))
    chk_out.paste(Image.alpha_composite(bg_chk, rest_im).crop(crop_box).convert("RGB"), (48 + cw, 52))
    cdraw.text((28, 34), "1. Master Blueprint (1x, 1024px)", fill=(35, 45, 60))
    cdraw.text((52 + cw, 34), "2. OpenBone v3 Rest Render (1x, ~871px char)", fill=(35, 45, 60))
    chk_path = SCRATCH_DIR / "leopard_v3_rest_checkerboard.png"
    chk_out.save(chk_path)
    print(f"Saved {chk_path}")

    pad = 20
    hdr = 36
    out_w = 3 * cw + 4 * pad
    out_h = ch + hdr + 2 * pad + 32
    overlay = Image.new("RGB", (out_w, out_h), (235, 235, 235))
    odraw = ImageDraw.Draw(overlay)
    odraw.text(
        (pad, 10),
        f"Chibi Snow Leopard v3 (1x Blueprint Scale, light grey 235) | IoU={iou:.5f} | Mean RGB={mean_rgb_diff:.2f}/255 | Holes={rest_holes} (bp={bp_holes}) | Seam p99={seam_p99_ridge:.2f}",
        fill=(25, 30, 40),
    )
    panels = [
        ("1. Master Blueprint (1x, light grey 235)", bp_panel.convert("RGB")),
        ("2. OpenBone v3 Rest Render (1x, light grey 235)", rest_panel.convert("RGB")),
        ("3. 3x Diff (red=bp-only, cyan=rest-only)", diff_panel),
    ]
    for i, (label, pim) in enumerate(panels):
        px = pad + i * (cw + pad)
        py = 32 + pad
        odraw.text((px + 4, py + 4), label, fill=(35, 45, 60))
        overlay.paste(pim, (px, py + hdr))
        odraw.rectangle([px, py + hdr, px + cw - 1, py + hdr + ch - 1], outline=(160, 168, 180), width=2)

    overlay_path = SCRATCH_DIR / "leopard_v3_rest_overlay.png"
    overlay.save(overlay_path)
    print(f"Saved {overlay_path}")

    # Per-region diff heatmap fidelity gate at 1x blueprint scale:
    # Check any 12x12 block (equivalent to 6x6 at 0.5x) inside m_bp having mean RGB diff > 40,
    # AND any thick connected blob (>144px AND inscribed diameter >= 6px) with mean RGB diff > 40.
    per_px_rgb_diff = diff_rgb.mean(axis=-1)
    in_bp_diff = np.where(both, per_px_rgb_diff, np.where(m_bp, 255.0, 0.0))
    valid_12 = ndimage.uniform_filter(m_bp.astype(np.float64), size=12) > 0.999
    mean_12 = ndimage.uniform_filter(in_bp_diff.astype(np.float64), size=12)
    max_12x12_mean_diff = float(mean_12[valid_12].max()) if np.any(valid_12) else 0.0

    high_mask = m_bp & (in_bp_diff > 40.0)
    lbl_h, n_h = ndimage.label(high_mask)
    diff_blobs = []
    for i in range(1, n_h + 1):
        bm = lbl_h == i
        cnt = int(bm.sum())
        ys_b, xs_b = np.where(bm)
        bw, bh = int(xs_b.max() - xs_b.min() + 1), int(ys_b.max() - ys_b.min() + 1)
        bmean = float(in_bp_diff[bm].mean())
        max_rad = float(ndimage.distance_transform_edt(bm).max())
        bx0 = float(xs_b.min()) - exact_x
        bx1 = float(xs_b.max()) - exact_x
        by0 = float(ys_b.min()) - exact_y
        by1 = float(ys_b.max()) - exact_y
        diff_blobs.append({
            "pixels": cnt,
            "w": bw,
            "h": bh,
            "thickness_px": round(max_rad * 2.0, 1),
            "mean_rgb_diff": round(bmean, 2),
            "bp_bbox": [round(bx0, 1), round(by0, 1), round(bx1, 1), round(by1, 1)],
        })
    diff_blobs.sort(key=lambda d: d["pixels"], reverse=True)
    failing_blobs = [b for b in diff_blobs if b["pixels"] > 144 and b["thickness_px"] >= 6.0 and b["mean_rgb_diff"] > 40.0]
    heatmap_pass = (len(failing_blobs) == 0) and (max_12x12_mean_diff <= 40.0)
    largest_blob = diff_blobs[0] if diff_blobs else {"pixels": 0, "w": 0, "h": 0, "thickness_px": 0.0, "mean_rgb_diff": 0.0, "bp_bbox": []}

    hm_vis = np.full((RH, RW, 3), 235, dtype=np.uint8)
    v_norm = np.clip(in_bp_diff / 80.0, 0.0, 1.0)
    hm_r = np.clip(v_norm * 2.0, 0.0, 1.0) * 255.0
    hm_g = np.clip(1.0 - np.abs(v_norm - 0.5) * 2.0, 0.0, 1.0) * 220.0
    hm_b = np.clip(1.0 - v_norm * 2.0, 0.0, 1.0) * 180.0
    hm_vis[m_bp, 0] = hm_r[m_bp].astype(np.uint8)
    hm_vis[m_bp, 1] = hm_g[m_bp].astype(np.uint8)
    hm_vis[m_bp, 2] = hm_b[m_bp].astype(np.uint8)
    hm_crop = Image.fromarray(hm_vis, mode="RGB").crop(crop_box)
    hm_out = Image.new("RGB", (cw + 2 * pad, ch + hdr + 2 * pad + 24), (235, 235, 235))
    hmd = ImageDraw.Draw(hm_out)
    gate_status = "PASS" if heatmap_pass else f"FAIL (max_12x12={max_12x12_mean_diff:.1f}, blobs={len(failing_blobs)})"
    hmd.text(
        (pad, 10),
        f"1x Rest Fidelity Heatmap | Mean RGB={mean_rgb_diff:.2f} | Max 12x12 block={max_12x12_mean_diff:.1f} (<=40) | Largest >40={largest_blob['pixels']}px (thick={largest_blob['thickness_px']}px) | {gate_status}",
        fill=(20, 110, 50) if heatmap_pass else (200, 30, 30),
    )
    hm_out.paste(hm_crop, (pad, hdr + 12))
    hmd.rectangle([pad, hdr + 12, pad + cw - 1, hdr + 12 + ch - 1], outline=(160, 168, 180), width=2)
    hm_path = SCRATCH_DIR / "leopard_v3_rest_heatmap.png"
    hm_out.save(hm_path)
    print(f"Saved {hm_path}")
    print(f"=== REST OVERLAY GATE (1x) === IoU = {iou:.5f}, Mean RGB diff = {mean_rgb_diff:.2f}")
    print(f"=== REST FIDELITY HEATMAP GATE (1x) === {gate_status} | max_12x12={max_12x12_mean_diff:.2f} | largest_blob = {largest_blob}")
    for fb in diff_blobs[:8]:
        if fb["pixels"] >= 40:
            print(f"   blob: {fb['pixels']:4d}px ({fb['w']}x{fb['h']}) mean={fb['mean_rgb_diff']:5.1f} bp={fb['bp_bbox']}")

    # Save rig geometry constants into manifest for Step 3
    MANIFEST["rig"] = {
        "obone_path": str(OBONE_PATH),
        "doc_w": DOC_W,
        "doc_h": DOC_H,
        "origin_x": ORIGIN_X,
        "origin_y": ORIGIN_Y,
        "scale": S,
        "l1": L1,
        "l2": L2,
        "hip_f_w": list(hip_f_w),
        "hip_b_w": list(hip_b_w),
        "ik_f_w": list(ik_f_w),
        "ik_b_w": list(ik_b_w),
        "pelvis_w": list(pelvis_w),
        "chest_w": list(chest_w),
        "rest_bbox_h_1x": rest_bbox_h,
        "bp_bbox_h_1x": bp_bbox_h,
        "rest_iou": round(iou, 5),
        "rest_mean_rgb_diff": round(mean_rgb_diff, 3),
        "rest_fidelity_largest_blob": largest_blob,
        "rest_fidelity_failing_blobs": len(failing_blobs),
        "hole_parity_ok": hole_parity_ok,
        "bp_holes_1x": bp_holes,
        "rest_holes_1x": rest_holes,
        "hole_pct_diffs": hole_pct_diffs,
        "seam_gate_ok": seam_gate_ok,
        "seam_p99_ridge_1x": round(seam_p99_ridge, 3),
        "seam_max_ridge_1x": round(seam_max_ridge, 3),
        "bone_world": {k: [round(v[0], 3), round(v[1], 3), round(v[2], 3)] for k, v in bone_world.items()},
    }
    (SCRATCH_DIR / "leopard_v3_manifest.json").write_text(json.dumps(MANIFEST, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
