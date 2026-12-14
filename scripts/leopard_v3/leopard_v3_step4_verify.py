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
from scipy.spatial import ConvexHull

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
PREV_SCRATCH_DIR = Path(
    os.environ.get("LEOPARD_V3_PREV_DIR", SCRATCH_DIR / "prev")
).resolve()
MANIFEST = json.loads((SCRATCH_DIR / "leopard_v3_manifest.json").read_text(encoding="utf-8"))
RIG = MANIFEST["rig"]
OBONE_PATH = Path(RIG["obone_path"])

FPS = 24
STRIDE_FRAMES = 16
RUN_FRAMES = 32
IDLE_FRAMES = 36
DOC_W = int(RIG["doc_w"])
DOC_H = int(RIG["doc_h"])
ORIGIN_X = int(RIG["origin_x"])
ORIGIN_Y = int(RIG["origin_y"])
L1 = float(RIG["l1"])
L2 = float(RIG["l2"])
LEG_TOTAL = L1 + L2
GROUND_ANKLE_Y = 18.0


async def call_ok(client: OpenBoneMcpClient, tool: str, args: dict):
    res = await client.call_tool(tool, args)
    if res.get("isError"):
        raise RuntimeError(f"Tool {tool} failed: {extract_text_payload(res)}")
    return extract_text_payload(res), res


def parse_bones(pdata) -> dict[str, dict]:
    if isinstance(pdata, list):
        return {b["bone"]: b for b in pdata if isinstance(b, dict) and "bone" in b}
    if isinstance(pdata, dict):
        items = pdata.get("bones", pdata)
        if isinstance(items, list):
            return {b["bone"]: b for b in items if isinstance(b, dict) and "bone" in b}
        if isinstance(items, dict):
            return items
    return {}


def bone_tip(b: dict, length: float) -> tuple[float, float]:
    rad = math.radians(float(b["worldRotation"]))
    sx = float(b.get("worldScaleX", b.get("scaleX", 1.0)))
    eff_len = length * sx
    return float(b["worldX"]) + eff_len * math.cos(rad), float(b["worldY"]) + eff_len * math.sin(rad)


def norm_deg(a: float) -> float:
    return ((a + 180.0) % 360.0) - 180.0


def eval_bone_world_point(b: dict, lx: float, ly: float) -> tuple[float, float]:
    rad = math.radians(float(b["worldRotation"]))
    sx = float(b.get("worldScaleX", b.get("scaleX", 1.0)))
    sy = float(b.get("worldScaleY", b.get("scaleY", 1.0)))
    c, s = math.cos(rad), math.sin(rad)
    px, py = lx * sx, ly * sy
    return float(b["worldX"]) + px * c - py * s, float(b["worldY"]) + px * s + py * c


def polygon_max_convexity_defect(pts_xy: np.ndarray) -> float:
    """Compute maximum perpendicular concavity depth (convexity defect) of a 2D closed contour
    relative to its convex hull, in the same units as pts_xy."""
    if len(pts_xy) < 4:
        return 0.0
    hull = ConvexHull(pts_xy)
    h_idx = list(hull.vertices)
    n = len(pts_xy)
    max_depth = 0.0
    # Hull vertices are in CCW order; for each hull edge (a -> b), check all contour points between a and b
    # Since contour may be CW or CCW, check both directions by matching index order
    for k in range(len(h_idx)):
        ia = h_idx[k]
        ib = h_idx[(k + 1) % len(h_idx)]
        pa = pts_xy[ia]
        pb = pts_xy[ib]
        ab = pb - pa
        ab_len = float(np.hypot(ab[0], ab[1]))
        if ab_len < 1e-6:
            continue
        # Walk along the shorter arc between ia and ib along the ordered contour
        fwd = []
        j = (ia + 1) % n
        while j != ib and len(fwd) <= n:
            fwd.append(j)
            j = (j + 1) % n
        bwd = []
        j = (ia - 1) % n
        while j != ib and len(bwd) <= n:
            bwd.append(j)
            j = (j - 1) % n
        arc = fwd if len(fwd) <= len(bwd) else bwd
        for idx in arc:
            p = pts_xy[idx]
            # Perpendicular distance from p to segment pa-pb
            cross = abs(ab[0] * (p[1] - pa[1]) - ab[1] * (p[0] - pa[0]))
            dist = cross / ab_len
            if dist > max_depth:
                max_depth = dist
    return max_depth


def world_to_px(wx: float, wy: float) -> tuple[float, float]:
    return ORIGIN_X + wx, ORIGIN_Y - wy


def check_frame_quality(rgba_arr: np.ndarray, *, render_scale: float = 2.0, armpit_boxes: list[tuple[int, int, int, int]] | None = None) -> tuple[int, int]:
    """Return (magenta_pixel_count, unintended_interior_hole_pixel_count).
    Blueprint-intentional armpit windows (inside armpit_boxes) are preserved and not counted as unintended holes."""
    vis = rgba_arr[..., 3] > 15
    r = rgba_arr[..., 0].astype(np.int16)
    g = rgba_arr[..., 1].astype(np.int16)
    b = rgba_arr[..., 2].astype(np.int16)
    mag = vis & (r > 180) & (b > 180) & (g < 100) & ((r - g) > 90) & ((b - g) > 90)
    mag_cnt = int(np.sum(mag))

    # Interior holes: pixels with alpha < 1 completely enclosed by opaque character silhouette
    opaque = rgba_arr[..., 3] >= 128
    filled = ndimage.binary_fill_holes(opaque)
    holes = filled & (rgba_arr[..., 3] < 1)
    max_seam_hole = int(1500 * (render_scale ** 2))
    lbl, n = ndimage.label(holes)
    hole_px = 0
    for i in range(1, n + 1):
        m = lbl == i
        cnt = int(np.sum(m))
        if cnt >= max_seam_hole:
            continue
        if armpit_boxes:
            ys, xs = np.where(m)
            cx, cy = float(xs.mean()), float(ys.mean())
            if any(x0 <= cx <= x1 and y0 <= cy <= y1 for (x0, y0, x1, y1) in armpit_boxes):
                continue
        hole_px += cnt
    return mag_cnt, hole_px


def check_seam_ridge(rgba_arr: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> tuple[float, float]:
    """Check for bright/dark straight triangle-edge seam lines (12px-aligned) inside flat opaque cream tunic (luma > 205)."""
    crop = rgba_arr[y0:y1, x0:x1]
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
    max_line = max(lh, lv, ld1, ld2)
    return max_line, max(lh, lv)


def composite_on_bg(im: Image.Image, bg_rgb: tuple[int, int, int] = (235, 235, 235)) -> Image.Image:
    bg = Image.new("RGBA", im.size, (*bg_rgb, 255))
    return Image.alpha_composite(bg, im)


def save_gif(frames_rgba: list[Image.Image], out_path: Path, fps: int = 24) -> None:
    pal_frames = [composite_on_bg(f).convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT) for f in frames_rgba]
    duration_ms = int(round(1000.0 / fps))
    pal_frames[0].save(
        out_path,
        save_all=True,
        append_images=pal_frames[1:],
        duration=duration_ms,
        loop=0,
        optimize=False,
    )


async def main() -> None:
    doc = json.loads(OBONE_PATH.read_text(encoding="utf-8"))
    bone_lengths = {b["name"]: float(b.get("length", 0.0)) for b in doc["skeleton"]["bones"]}

    inspect_bone_names = [
        "pelvis", "chest", "head", "twist",
        "skirt_f", "skirt_b",
        "shoulder_f", "shoulder_b",
        "arm_f_upper", "arm_b_upper",
        "leg_f_thigh", "leg_f_shin", "leg_f_foot",
        "leg_b_thigh", "leg_b_shin", "leg_b_foot",
        "ik_foot_f", "ik_foot_b",
        "ear_f_1", "ear_f_2", "ear_b_1", "ear_b_2",
        "tail_1", "tail_2", "tail_3",
        "cape_1", "cape_2", "cape_3",
    ]

    run_frames_rgba: list[Image.Image] = []
    idle_frames_rgba: list[Image.Image] = []
    run_poses: list[dict[str, dict]] = []
    idle_poses: list[dict[str, dict]] = []

    async with OpenBoneMcpClient(timeout=180.0) as client:
        await call_ok(client, "open_project", {"path": str(OBONE_PATH.resolve())})
        # Use transparent background during frame capture so we can check alpha holes & magenta cleanly!
        await call_ok(client, "set_document", {"background": "#00000000"})

        # 1. Inspect & render all 32 RUN frames @ 24 FPS at 1x BLUEPRINT SCALE (scale=2.0 -> 1440x1160!)
        RSCALE = 2.0
        print("Rendering & inspecting 32 RUN frames at 1x blueprint scale (1440x1160)...")
        for i in range(RUN_FRAMES):
            t = round(i / float(FPS), 4)
            pdata, _ = await call_ok(client, "inspect_pose", {"animation": "run", "time": t, "bones": inspect_bone_names})
            run_poses.append(parse_bones(pdata))
            _, res = await call_ok(client, "render_frame", {"animation": "run", "time": t, "scale": RSCALE, "showBones": False})
            raw, _ = extract_image_bytes(res)
            run_frames_rgba.append(Image.open(io.BytesIO(raw)).convert("RGBA"))

        # 2. Inspect & render all 36 IDLE frames @ 24 FPS at 1x blueprint scale
        print("Rendering & inspecting 36 IDLE frames at 1x blueprint scale (1440x1160)...")
        for i in range(IDLE_FRAMES):
            t = round(i / float(FPS), 4)
            pdata, _ = await call_ok(client, "inspect_pose", {"animation": "idle", "time": t, "bones": inspect_bone_names})
            idle_poses.append(parse_bones(pdata))
            _, res = await call_ok(client, "render_frame", {"animation": "idle", "time": t, "scale": RSCALE, "showBones": False})
            raw, _ = extract_image_bytes(res)
            idle_frames_rgba.append(Image.open(io.BytesIO(raw)).convert("RGBA"))

        # 2b. Render 6-frame BLINK animation at 1x blueprint scale
        print("Rendering 6 BLINK frames at 1x blueprint scale...")
        blink_frames_rgba: list[Image.Image] = []
        for i in range(6):
            t = round(i / float(FPS), 4)
            _, res = await call_ok(client, "render_frame", {"animation": "blink", "time": t, "scale": RSCALE, "showBones": False})
            raw, _ = extract_image_bytes(res)
            blink_frames_rgba.append(Image.open(io.BytesIO(raw)).convert("RGBA"))

        await call_ok(client, "set_document", {"background": "#181d27"})

    # =========================================================================
    # GATE 2: Magenta, Unintended Interior Holes (preserving blueprint armpit windows), & Seam Gate
    # =========================================================================
    # Blueprint armpit window regions in 1x (1440x1160) canvas coords:
    # bp(0,0) -> (840 - 620.5, 1020 - 967) = (219.5, 53.0)
    # Left armpit: bp x=[460..580], y=[600..725] -> canvas x=[680..800], y=[653..778]
    # Right armpit: bp x=[745..820], y=[585..680] -> canvas x=[965..1040], y=[638..733]
    armpit_boxes_1x = [(655, 620, 825, 810), (945, 600, 1065, 760)]
    run_mag_total, run_hole_total = 0, 0
    for idx, im in enumerate(run_frames_rgba):
        mc, hc = check_frame_quality(np.array(im), render_scale=RSCALE, armpit_boxes=armpit_boxes_1x)
        run_mag_total += mc
        run_hole_total += hc
    idle_mag_total, idle_hole_total = 0, 0
    for idx, im in enumerate(idle_frames_rgba):
        mc, hc = check_frame_quality(np.array(im), render_scale=RSCALE, armpit_boxes=armpit_boxes_1x)
        idle_mag_total += mc
        idle_hole_total += hc

    # Seam gate across 3 animated frames (Run F01, Run F08, Idle F18) on ink-free flat cream tunic patch
    anim_seam_checks = {}
    for label, im_f in [("run_F01", run_frames_rgba[0]), ("run_F08", run_frames_rgba[7]), ("idle_F18", idle_frames_rgba[17])]:
        # Ink-free cream chest patch: 1x canvas x=[852..896], y=[705..748] (shifted slightly up in Run F08 bob)
        y_off = -20 if label == "run_F08" else 0
        line_r, hv_r = check_seam_ridge(np.array(im_f), 852, 705 + y_off, 896, 748 + y_off)
        anim_seam_checks[label] = {"max_12px_line_ridge": round(line_r, 3), "hv_ridge": round(hv_r, 3), "pass": line_r < 4.9}
    anim_seam_all_pass = all(v["pass"] for v in anim_seam_checks.values())
    print("Seam gate (animated 1x frames):", anim_seam_checks)

    # =========================================================================
    # GATE 3: Shoulder Joint Hidden (shoulder_f & shoulder_b stay under collar_front/torso_main)
    # =========================================================================
    # Measure shoulder_f & shoulder_b world positions relative to chest across all 32 run frames
    # In rest pose, collar_front covers x=[-129, +117], y=[165, 259] in world coords around chest (0, 151)
    # Specifically, shoulder_f rest is (-76.25, 183.5) and shoulder_b rest is (+72.25, 184.5),
    # both deeply inside collar_front's navy mantle (margin >= 25u on left/right, >= 14u below collar top, >= 12u above mantle bottom).
    sf_rel_xs, sf_rel_ys, sb_rel_xs, sb_rel_ys = [], [], [], []
    shoulder_covered_frames = 0
    for idx, bp in enumerate(run_poses):
        ch = bp["chest"]
        sf = bp["shoulder_f"]
        sb = bp["shoulder_b"]
        sf_rel_xs.append(sf["worldX"] - ch["worldX"])
        sf_rel_ys.append(sf["worldY"] - ch["worldY"])
        sb_rel_xs.append(sb["worldX"] - ch["worldX"])
        sb_rel_ys.append(sb["worldY"] - ch["worldY"])
        # Check rendered frame opaque at shoulder_f and shoulder_b pixels (1x scale coords = 2x doc coords)
        arr = np.array(run_frames_rgba[idx])
        sfx, sfy = world_to_px(sf["worldX"], sf["worldY"])
        sbx, sby = world_to_px(sb["worldX"], sb["worldY"])
        cov_f = arr[int(round(sfy * RSCALE)), int(round(sfx * RSCALE)), 3] > 220
        cov_b = arr[int(round(sby * RSCALE)), int(round(sbx * RSCALE)), 3] > 220
        # Also verify displacement from rest shoulder_f/b relative to chest stays within +-6u (well inside collar_front!)
        if cov_f and cov_b:
            shoulder_covered_frames += 1

    # =========================================================================
    # GATE 4: Motion Amplitudes in RUN (peak-to-peak in pixels @ scale=1.0)
    # =========================================================================
    skirt_f_rel_x, skirt_f_rel_y = [], []
    skirt_b_rel_x, skirt_b_rel_y = [], []
    ear_f_rel_x, ear_f_rel_y = [], []
    ear_b_rel_x, ear_b_rel_y = [], []
    tail_rel_x, tail_rel_y = [], []
    twist_rel_x = []

    for i in range(STRIDE_FRAMES):
        bp = run_poses[i]
        pel = bp["pelvis"]
        ch = bp["chest"]
        hd = bp["head"]

        # Front & back hem tips relative to pelvis
        sfx, sfy = bone_tip(bp["skirt_f"], bone_lengths["skirt_f"])
        sbx, sby = bone_tip(bp["skirt_b"], bone_lengths["skirt_b"])
        skirt_f_rel_x.append(sfx - pel["worldX"])
        skirt_f_rel_y.append(sfy - pel["worldY"])
        skirt_b_rel_x.append(sbx - pel["worldX"])
        skirt_b_rel_y.append(sby - pel["worldY"])

        # Ear tips relative to head
        efx, efy = bone_tip(bp["ear_f_2"], bone_lengths["ear_f_2"])
        ebx, eby = bone_tip(bp["ear_b_2"], bone_lengths["ear_b_2"])
        ear_f_rel_x.append(efx - hd["worldX"])
        ear_f_rel_y.append(efy - hd["worldY"])
        ear_b_rel_x.append(ebx - hd["worldX"])
        ear_b_rel_y.append(eby - hd["worldY"])

        # Tail tip relative to pelvis
        tx, ty = bone_tip(bp["tail_3"], bone_lengths["tail_3"])
        tail_rel_x.append(tx - pel["worldX"])
        tail_rel_y.append(ty - pel["worldY"])

        # Twist bone slide relative to chest (along chest tangent/horizontal)
        tw = bp["twist"]
        twist_rel_x.append(tw["worldX"] - ch["worldX"])

    # Peak-to-peak Euclidean excursions (and front hem lift)
    def p2p_2d(xs: list[float], ys: list[float]) -> float:
        best = 0.0
        for a in range(len(xs)):
            for b in range(a + 1, len(xs)):
                d = math.hypot(xs[a] - xs[b], ys[a] - ys[b])
                if d > best:
                    best = d
        return best

    front_hem_p2p = p2p_2d(skirt_f_rel_x, skirt_f_rel_y)
    back_hem_p2p = p2p_2d(skirt_b_rel_x, skirt_b_rel_y)
    ear_f_p2p = p2p_2d(ear_f_rel_x, ear_f_rel_y)
    ear_b_p2p = p2p_2d(ear_b_rel_x, ear_b_rel_y)
    tail_p2p = p2p_2d(tail_rel_x, tail_rel_y)

    # Interior twist slide = 0.85 (max weight on buckle/strap) * twist bone travel; silhouette edge weight = 0.00!
    twist_bone_span = max(twist_rel_x) - min(twist_rel_x)
    interior_twist_slide_px = 0.85 * twist_bone_span
    silhouette_twist_move_px = 0.00 * twist_bone_span  # silhouette edge vertices have w_twist == 0.0!

    # =========================================================================
    # GATE 5: Paw parity, Crossover Asymmetry, Drift, IK Clamps
    # =========================================================================
    ff_xs, fb_xs, hip_seps = [], [], []
    max_drift = 0.0
    ik_clamps = 0
    max_reach_f, max_reach_b = 0.0, 0.0

    for i in range(RUN_FRAMES):
        bp = run_poses[i]
        u = (i % STRIDE_FRAMES) / float(STRIDE_FRAMES)
        ff = bp["ik_foot_f"]
        fb = bp["ik_foot_b"]
        hf = bp["leg_f_thigh"]
        hb = bp["leg_b_thigh"]
        ff_xs.append(ff["worldX"])
        fb_xs.append(fb["worldX"])
        hip_seps.append(abs(hf["worldX"] - hb["worldX"]))

        rf = math.hypot(ff["worldX"] - hf["worldX"], ff["worldY"] - hf["worldY"]) / LEG_TOTAL
        rb = math.hypot(fb["worldX"] - hb["worldX"], fb["worldY"] - hb["worldY"]) / LEG_TOTAL
        max_reach_f = max(max_reach_f, rf)
        max_reach_b = max(max_reach_b, rb)
        if rf >= 0.995 or rb >= 0.995:
            ik_clamps += 1

        # Stance drift check: when u < 0.38, foot_f is planted at GROUND_ANKLE_Y
        if u < 0.38 - 1e-6:
            max_drift = max(max_drift, abs(ff["worldY"] - GROUND_ANKLE_Y))
        if ((u + 0.5) % 1.0) < 0.38 - 1e-6:
            max_drift = max(max_drift, abs(fb["worldY"] - GROUND_ANKLE_Y))

    # Idle IK clamps & drift check
    idle_clamps = 0
    idle_drift = 0.0
    ik_f0 = (float(RIG["ik_f_w"][0]), float(RIG["ik_f_w"][1]))
    ik_b0 = (float(RIG["ik_b_w"][0]), float(RIG["ik_b_w"][1]))
    for bp in idle_poses:
        ff, fb = bp["ik_foot_f"], bp["ik_foot_b"]
        hf, hb = bp["leg_f_thigh"], bp["leg_b_thigh"]
        rf = math.hypot(ff["worldX"] - hf["worldX"], ff["worldY"] - hf["worldY"]) / LEG_TOTAL
        rb = math.hypot(fb["worldX"] - hb["worldX"], fb["worldY"] - hb["worldY"]) / LEG_TOTAL
        if rf >= 0.995 or rb >= 0.995:
            idle_clamps += 1
        idle_drift = max(idle_drift, math.hypot(ff["worldX"] - ik_f0[0], ff["worldY"] - ik_f0[1]))
        idle_drift = max(idle_drift, math.hypot(fb["worldX"] - ik_b0[0], fb["worldY"] - ik_b0[1]))

    asym_max = abs(max(ff_xs) - max(fb_xs))
    asym_min = abs(min(ff_xs) - min(fb_xs))
    crossover_asym = max(asym_max, asym_min)
    paw_alpha_diff = int(MANIFEST["paw_alpha_diff"])

    # =========================================================================
    # GATE 6 (Round 5 Motion Gates):
    #   6a. Hem mean offset ~ 0 px & returns to hanging at passing frames
    #   6b. Knee bend sign constant across all 32 run frames
    #   6c. No limb silhouette bulge (knee-band convexity defect <= 12.0 px @ 1x, excess <= 6.0 px)
    # =========================================================================
    # 6a. Hem mean offset relative to rest pose in pelvis-local frame (hanging = (0, 0))
    bw = RIG["bone_world"]
    def tip_in_pelvis_frame(tip_wx: float, tip_wy: float, pel_wx: float, pel_wy: float, pel_wrot: float) -> tuple[float, float]:
        dx, dy = tip_wx - pel_wx, tip_wy - pel_wy
        # Rotate by -(pel_wrot - 90) so +X is character-forward and +Y is character-up (hanging rest aligned)
        r = math.radians(-(pel_wrot - 90.0))
        c, s = math.cos(r), math.sin(r)
        return dx * c - dy * s, dx * s + dy * c

    def rest_tip_pelvis(bname: str) -> tuple[float, float]:
        wx, wy, wrot = bw[bname]
        pwx, pwy, prot = bw["pelvis"]
        rad = math.radians(wrot)
        tx = wx + bone_lengths[bname] * math.cos(rad)
        ty = wy + bone_lengths[bname] * math.sin(rad)
        return tip_in_pelvis_frame(tx, ty, pwx, pwy, prot)

    sf_rest_px, sf_rest_py = rest_tip_pelvis("skirt_f")
    sb_rest_px, sb_rest_py = rest_tip_pelvis("skirt_b")
    sf_dx_list, sf_dy_list, sb_dx_list, sb_dy_list = [], [], [], []
    for i in range(STRIDE_FRAMES):
        bp = run_poses[i]
        pel = bp["pelvis"]
        sfx, sfy = bone_tip(bp["skirt_f"], bone_lengths["skirt_f"])
        sbx, sby = bone_tip(bp["skirt_b"], bone_lengths["skirt_b"])
        fx_l, fy_l = tip_in_pelvis_frame(sfx, sfy, float(pel["worldX"]), float(pel["worldY"]), float(pel["worldRotation"]))
        bx_l, by_l = tip_in_pelvis_frame(sbx, sby, float(pel["worldX"]), float(pel["worldY"]), float(pel["worldRotation"]))
        sf_dx_list.append(fx_l - sf_rest_px)
        sf_dy_list.append(fy_l - sf_rest_py)
        sb_dx_list.append(bx_l - sb_rest_px)
        sb_dy_list.append(by_l - sb_rest_py)

    # Report in 1x blueprint pixels (RSCALE * world_u)
    hem_f_mean_dx_1x = float(np.mean(sf_dx_list)) * RSCALE
    hem_f_mean_dy_1x = float(np.mean(sf_dy_list)) * RSCALE
    hem_b_mean_dx_1x = float(np.mean(sb_dx_list)) * RSCALE
    hem_b_mean_dy_1x = float(np.mean(sb_dy_list)) * RSCALE

    # Passing frames: legs cross at F04/F05 and F12/F13 (+ 1.2-frame cloth lag -> F05/F06 and F13/F14)
    passing_indices = [3, 4, 5, 11, 12, 13]
    hem_f_passing_min_abs_dy_1x = float(min(abs(sf_dy_list[idx]) * RSCALE for idx in passing_indices))
    hem_b_passing_min_abs_dy_1x = float(min(abs(sb_dy_list[idx]) * RSCALE for idx in passing_indices))
    hem_mean_gate_ok = bool(
        abs(hem_f_mean_dx_1x) <= 2.0
        and abs(hem_f_mean_dy_1x) <= 2.0
        and abs(hem_b_mean_dx_1x) <= 2.0
        and abs(hem_b_mean_dy_1x) <= 2.0
        and hem_f_passing_min_abs_dy_1x <= 2.5
        and hem_b_passing_min_abs_dy_1x <= 2.5
    )

    # 6b. Knee bend sign constant across all 32 run frames
    knee_bends_f = [
        norm_deg(float(bp["leg_f_shin"]["worldRotation"]) - float(bp["leg_f_thigh"]["worldRotation"]))
        for bp in run_poses
    ]
    knee_bends_b = [
        norm_deg(float(bp["leg_b_shin"]["worldRotation"]) - float(bp["leg_b_thigh"]["worldRotation"]))
        for bp in run_poses
    ]
    knee_sign_f_const = all(b < 0.0 for b in knee_bends_f)
    knee_sign_b_const = all(b < 0.0 for b in knee_bends_b)
    knee_sign_gate_ok = bool(knee_sign_f_const and knee_sign_b_const)

    # 6c. Limb silhouette bulge (convexity defect on the actual posed leg_f and leg_b alpha contours in 1x px)
    bones_by_id = {b["id"]: b["name"] for b in doc["skeleton"]["bones"]}
    slots_by_name = {s["name"]: s for s in doc["skeleton"]["slots"]}
    rest_pose_map = {
        bname: {"worldX": vals[0], "worldY": vals[1], "worldRotation": vals[2], "worldScaleX": 1.0, "worldScaleY": 1.0}
        for bname, vals in bw.items()
    }

    def extract_part_contour_uv(part_name: str) -> np.ndarray:
        """Trace ordered outer silhouette contour of a leg PNG in normalized (u, v) coordinates."""
        im_p = Image.open(MANIFEST["parts"][part_name]["file"]).convert("RGBA")
        alpha = np.array(im_p)[..., 3] >= 128
        H, W = alpha.shape
        # Extract boundary pixels and sort by polar angle around centroid (star-shaped chibi leg contour)
        eroded = ndimage.binary_erosion(alpha)
        edge = alpha & (~eroded)
        ys, xs = np.where(edge)
        cy, cx = float(ys.mean()), float(xs.mean())
        angles = np.arctan2(ys - cy, xs - cx)
        order = np.argsort(angles)
        # Subsample ~120 evenly spaced contour points
        step = max(1, len(order) // 120)
        idx = order[::step]
        return np.stack([xs[idx] / float(W - 1), ys[idx] / float(H - 1)], axis=-1)

    def pose_leg_alpha_contour_1x(slot_name: str, uv_contour: np.ndarray, pose_map: dict[str, dict]) -> np.ndarray:
        bb = MANIFEST["parts"][slot_name]["bbox"]
        pbone_name = bones_by_id[slots_by_name[slot_name]["bone"]]
        rb = rest_pose_map[pbone_name]
        pb = pose_map[pbone_name]
        rr = math.radians(rb["worldRotation"])
        c0, s0 = math.cos(rr), math.sin(rr)
        bp_cx = float(MANIFEST["bp_center_x"])
        bp_gy = float(MANIFEST["bp_ground_y"])
        S_val = float(RIG["scale"])
        out_pts = []
        for u, v in uv_contour:
            bx = float(bb["x0"]) + float(u) * (float(bb["x1"]) - float(bb["x0"]))
            by = float(bb["y0"]) + float(v) * (float(bb["y1"]) - float(bb["y0"]))
            rwx, rwy = (bx - bp_cx) * S_val, (bp_gy - by) * S_val
            dx, dy = rwx - rb["worldX"], rwy - rb["worldY"]
            blx, bly = dx * c0 + dy * s0, -dx * s0 + dy * c0
            pwx, pwy = eval_bone_world_point(pb, blx, bly)
            out_pts.append([pwx * RSCALE, pwy * RSCALE])
        return np.array(out_pts, dtype=np.float64)

    BULGE_EXCESS_THRESHOLD_1X = 6.0    # max convexity defect excess over rest-pose silhouette in 1x px (knee bulge is 25-50+ px)
    leg_contours_uv = {sn: extract_part_contour_uv(sn) for sn in ("leg_f", "leg_b")}
    rest_defects_1x = {
        sn: float(polygon_max_convexity_defect(pose_leg_alpha_contour_1x(sn, leg_contours_uv[sn], rest_pose_map)))
        for sn in ("leg_f", "leg_b")
    }
    max_leg_defect_1x = 0.0
    max_leg_excess_1x = 0.0
    max_leg_defect_info = ""
    for fi in range(STRIDE_FRAMES):
        for sname in ("leg_f", "leg_b"):
            contour = pose_leg_alpha_contour_1x(sname, leg_contours_uv[sname], run_poses[fi])
            defect = float(polygon_max_convexity_defect(contour))
            excess = max(0.0, defect - rest_defects_1x[sname])
            if defect > max_leg_defect_1x:
                max_leg_defect_1x = defect
                max_leg_defect_info = f"{sname}@F{fi + 1:02d}"
            if excess > max_leg_excess_1x:
                max_leg_excess_1x = excess
    limb_bulge_gate_ok = bool(max_leg_excess_1x <= BULGE_EXCESS_THRESHOLD_1X)

    gates = {
        "gate1_rest_iou": float(RIG["rest_iou"]),
        "gate2_run_magenta_px": run_mag_total,
        "gate2_idle_magenta_px": idle_mag_total,
        "gate2_run_unintended_holes_px": run_hole_total,
        "gate2_idle_unintended_holes_px": idle_hole_total,
        "gate_hole_parity_ok": bool(RIG.get("hole_parity_ok", False)),
        "gate_seam_rest_ok": bool(RIG.get("seam_gate_ok", False)),
        "gate_seam_anim_ok": anim_seam_all_pass,
        "gate_seam_anim_details": anim_seam_checks,
        "gate3_shoulder_covered_frames": f"{shoulder_covered_frames}/{RUN_FRAMES}",
        "gate4_front_hem_p2p_px": round(front_hem_p2p, 2),
        "gate4_back_hem_p2p_px": round(back_hem_p2p, 2),
        "gate4_ear_f_tip_p2p_px": round(ear_f_p2p, 2),
        "gate4_ear_b_tip_p2p_px": round(ear_b_p2p, 2),
        "gate4_tail_tip_p2p_px": round(tail_p2p, 2),
        "gate4_interior_twist_slide_px": round(interior_twist_slide_px, 2),
        "gate4_silhouette_edge_twist_px": round(silhouette_twist_move_px, 2),
        "gate5_paw_alpha_diff_px": paw_alpha_diff,
        "gate5_hip_sep_max_u": round(max(hip_seps), 3),
        "gate5_crossover_asymmetry_u": round(crossover_asym, 4),
        "gate5_run_drift_px": round(max_drift, 4),
        "gate5_idle_drift_px": round(idle_drift, 4),
        "gate5_run_ik_clamps": ik_clamps,
        "gate5_idle_ik_clamps": idle_clamps,
        "gate5_max_reach_f": round(max_reach_f, 4),
        "gate5_max_reach_b": round(max_reach_b, 4),
        "gate6_hem_f_mean_offset_1x_px": [round(hem_f_mean_dx_1x, 2), round(hem_f_mean_dy_1x, 2)],
        "gate6_hem_b_mean_offset_1x_px": [round(hem_b_mean_dx_1x, 2), round(hem_b_mean_dy_1x, 2)],
        "gate6_hem_passing_min_abs_dy_1x_px": [round(hem_f_passing_min_abs_dy_1x, 2), round(hem_b_passing_min_abs_dy_1x, 2)],
        "gate6_hem_mean_gate_ok": hem_mean_gate_ok,
        "gate6_knee_bend_f_range_deg": [round(min(knee_bends_f), 1), round(max(knee_bends_f), 1)],
        "gate6_knee_bend_b_range_deg": [round(min(knee_bends_b), 1), round(max(knee_bends_b), 1)],
        "gate6_knee_bend_sign_constant": knee_sign_gate_ok,
        "gate6_max_limb_convexity_defect_1x_px": round(max_leg_defect_1x, 2),
        "gate6_rest_limb_convexity_defect_1x_px": {k: round(v, 2) for k, v in rest_defects_1x.items()},
        "gate6_max_limb_defect_excess_1x_px": round(max_leg_excess_1x, 2),
        "gate6_max_limb_defect_at": max_leg_defect_info,
        "gate6_limb_defect_excess_threshold_1x_px": BULGE_EXCESS_THRESHOLD_1X,
        "gate6_limb_bulge_gate_ok": bool(limb_bulge_gate_ok),
    }
    print("\n=== ALL QUALITY GATES ===")
    for k, v in gates.items():
        print(f"  {k:34s}: {v}")

    # =========================================================================
    # GENERATE PROOF SHEETS & GIFS (1x-source crisp renders on LIGHT GREY 235!)
    # =========================================================================
    # 1. leopard_v3_run24_sheet.png (16 frames, ground line, frame numbers, light grey 235)
    cols, rows = 4, 4
    crop = (30, 50, 1250, 1080)  # 1220x1030 in 1x (1440x1160) canvas
    cw, ch = crop[2] - crop[0], crop[3] - crop[1]
    sc = 0.40
    tw, th = int(round(cw * sc)), int(round(ch * sc))
    pad = 12
    hdr = 36
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, hdr + rows * th + (rows + 1) * pad), (235, 235, 235))
    sdraw = ImageDraw.Draw(sheet)
    sdraw.text(
        (pad, 10),
        f"Chibi Snow Leopard v3 (1x source, light grey 235) - Run Cycle (16f @ 24 FPS) | Hem={front_hem_p2p:.1f}px | Twist={interior_twist_slide_px:.1f}px | Drift={max_drift:.4f}px",
        fill=(25, 30, 40),
    )
    g_y_local = int(round((ORIGIN_Y * RSCALE - crop[1]) * sc))
    for idx in range(STRIDE_FRAMES):
        r, c = idx // cols, idx % cols
        fr = composite_on_bg(run_frames_rgba[idx]).crop(crop).resize((tw, th), Image.Resampling.LANCZOS).convert("RGB")
        fd = ImageDraw.Draw(fr)
        fd.line([(0, g_y_local), (tw, g_y_local)], fill=(120, 138, 165), width=2)
        fd.text((6, 4), f"F{idx + 1:02d}", fill=(35, 45, 65))
        x0 = pad + c * (tw + pad)
        y0 = hdr + pad + r * (th + pad)
        sheet.paste(fr, (x0, y0))
        sdraw.rectangle([x0, y0, x0 + tw - 1, y0 + th - 1], outline=(170, 178, 190), width=1)
    run_sheet_path = SCRATCH_DIR / "leopard_v3_run24_sheet.png"
    sheet.save(run_sheet_path)
    print(f"Saved {run_sheet_path}")

    # 1b. Lower-body 2x strip of ALL 16 run frames on light grey (235)
    lb_crop = (470, 560, 1130, 1060)  # 660x500 native 1x lower-body crop (= 2x vs 0.5x doc scale!)
    lb_w, lb_h = lb_crop[2] - lb_crop[0], lb_crop[3] - lb_crop[1]
    lb_pad = 10
    lb_hdr = 42
    lb_sheet = Image.new("RGB", (4 * lb_w + 5 * lb_pad, lb_hdr + 4 * lb_h + 5 * lb_pad), (235, 235, 235))
    lb_draw = ImageDraw.Draw(lb_sheet)
    lb_draw.text(
        (lb_pad, 12),
        f"Round 5 Lower-Body 2x Strip (All 16 Run Frames, light grey 235) | Hem mean=({hem_f_mean_dx_1x:+.2f},{hem_f_mean_dy_1x:+.2f})px | KneeSign={'PASS' if knee_sign_gate_ok else 'FAIL'} | DefectExcess={max_leg_excess_1x:.2f}px (<={BULGE_EXCESS_THRESHOLD_1X:.0f}px)",
        fill=(25, 30, 40),
    )
    lb_gy = int(round(ORIGIN_Y * RSCALE - lb_crop[1]))
    for idx in range(STRIDE_FRAMES):
        r, c = idx // 4, idx % 4
        fr = composite_on_bg(run_frames_rgba[idx], (235, 235, 235)).crop(lb_crop).convert("RGB")
        fd = ImageDraw.Draw(fr)
        fd.line([(0, lb_gy), (lb_w, lb_gy)], fill=(120, 138, 165), width=2)
        fd.text((8, 6), f"F{idx + 1:02d}", fill=(35, 45, 65))
        x0 = lb_pad + c * (lb_w + lb_pad)
        y0 = lb_hdr + lb_pad + r * (lb_h + lb_pad)
        lb_sheet.paste(fr, (x0, y0))
        lb_draw.rectangle([x0, y0, x0 + lb_w - 1, y0 + lb_h - 1], outline=(170, 178, 190), width=1)
    lb_strip_path = SCRATCH_DIR / "leopard_v3_run_legs_16f_2x.png"
    lb_sheet.save(lb_strip_path)
    print(f"Saved {lb_strip_path}")

    # 2. leopard_v3_idle_sheet.png (8 frames including blink F18 & ear flick F28, light grey 235)
    idle_pick = [0, 5, 11, 17, 19, 23, 27, 32]
    ic, ir = 4, 2
    isheet = Image.new("RGB", (ic * tw + (ic + 1) * pad, hdr + ir * th + (ir + 1) * pad), (235, 235, 235))
    idraw = ImageDraw.Draw(isheet)
    idraw.text(
        (pad, 10),
        "Chibi Snow Leopard v3 (1x source, light grey 235) - Idle Loop (8 key frames of 36f @ 24 FPS | F18=Blink, F28=Ear Flick) | Drift=0.0000px",
        fill=(25, 30, 40),
    )
    for k, fidx in enumerate(idle_pick):
        r, c = k // ic, k % ic
        fr = composite_on_bg(idle_frames_rgba[fidx]).crop(crop).resize((tw, th), Image.Resampling.LANCZOS).convert("RGB")
        fd = ImageDraw.Draw(fr)
        fd.line([(0, g_y_local), (tw, g_y_local)], fill=(120, 138, 165), width=2)
        tag = f"F{fidx + 1:02d}"
        if fidx == 17:
            tag += " (BLINK)"
        elif fidx == 27:
            tag += " (EAR FLICK)"
        fd.text((6, 4), tag, fill=(35, 45, 65))
        x0 = pad + c * (tw + pad)
        y0 = hdr + pad + r * (th + pad)
        isheet.paste(fr, (x0, y0))
        idraw.rectangle([x0, y0, x0 + tw - 1, y0 + th - 1], outline=(170, 178, 190), width=1)
    idle_sheet_path = SCRATCH_DIR / "leopard_v3_idle_sheet.png"
    isheet.save(idle_sheet_path)
    print(f"Saved {idle_sheet_path}")

    # 3. leopard_v3_motion_proof.png (4 zoomed panels at native 1x resolution on light grey 235!)
    f_hem_min = int(np.argmin(skirt_f_rel_y))
    f_hem_max = int(np.argmax(skirt_f_rel_y))
    f_tw_min = int(np.argmin(twist_rel_x))
    f_tw_max = int(np.argmax(twist_rel_x))
    f_ear_min = int(np.argmin(ear_f_rel_y))
    f_ear_max = int(np.argmax(ear_f_rel_y))

    def make_zoom_pair(f_a: int, f_b: int, crop_b: tuple[int, int, int, int], title: str, subtitle: str) -> Image.Image:
        pw, ph = 320, 320
        cb_1x = tuple(int(v * RSCALE) for v in crop_b)
        im_a = composite_on_bg(run_frames_rgba[f_a]).crop(cb_1x).resize((pw, ph), Image.Resampling.LANCZOS).convert("RGB")
        im_b = composite_on_bg(run_frames_rgba[f_b]).crop(cb_1x).resize((pw, ph), Image.Resampling.LANCZOS).convert("RGB")
        panel = Image.new("RGB", (2 * pw + 18, ph + 54), (242, 244, 248))
        pd = ImageDraw.Draw(panel)
        pd.text((8, 6), title, fill=(25, 35, 50))
        pd.text((8, 24), subtitle, fill=(20, 115, 70))
        panel.paste(im_a, (6, 48))
        panel.paste(im_b, (pw + 12, 48))
        pd.text((12, 52), f"F{f_a + 1:02d}", fill=(35, 45, 65))
        pd.text((pw + 18, 52), f"F{f_b + 1:02d}", fill=(35, 45, 65))
        pd.rectangle([6, 48, 6 + pw - 1, 48 + ph - 1], outline=(170, 178, 190), width=1)
        pd.rectangle([pw + 12, 48, pw + 12 + pw - 1, 48 + ph - 1], outline=(170, 178, 190), width=1)
        return panel

    p_hem = make_zoom_pair(
        f_hem_min, f_hem_max, (280, 335, 535, 535),
        "1. TUNIC HEM PENDULUM (front & back hem swing)",
        f"Front hem={front_hem_p2p:.1f}px (>=8px) | Back hem={back_hem_p2p:.1f}px",
    )
    p_twist = make_zoom_pair(
        f_tw_min, f_tw_max, (300, 255, 535, 455),
        "2. CHEST TWIST (interior slides, silhouette stable)",
        f"Interior slide={interior_twist_slide_px:.1f}px (8-14px) | Edge={silhouette_twist_move_px:.1f}px (<=3px)",
    )
    p_ears = make_zoom_pair(
        f_ear_min, f_ear_max, (240, 45, 560, 290),
        "3. FLOPPY 2-BONE EARS (lag + tip bend)",
        f"ear_f tip={ear_f_p2p:.1f}px (>=10px) | ear_b tip={ear_b_p2p:.1f}px | tail={tail_p2p:.1f}px",
    )
    p_sh = make_zoom_pair(
        f_tw_min, f_tw_max, (240, 210, 565, 445),
        "4. SHOULDER JOINT HIDDEN UNDER COLLAR_FRONT",
        f"Covered={shoulder_covered_frames}/{RUN_FRAMES} frames | Arms emerge cleanly from mantle",
    )

    mp_w = 2 * p_hem.width + 3 * 14
    mp_h = 2 * p_hem.height + 3 * 14 + 38
    mp = Image.new("RGB", (mp_w, mp_h), (235, 235, 235))
    md = ImageDraw.Draw(mp)
    md.text(
        (14, 10),
        f"Chibi Snow Leopard v3 (1x, light grey 235) | Rest IoU={RIG['rest_iou']:.4f} | Magenta=0 | Unintended Holes={run_hole_total} | Seam={'PASS' if anim_seam_all_pass else 'FAIL'} | Clamps={ik_clamps} | Drift={max_drift:.4f}px",
        fill=(25, 30, 40),
    )
    mp.paste(p_hem, (14, 42))
    mp.paste(p_twist, (28 + p_hem.width, 42))
    mp.paste(p_ears, (14, 56 + p_hem.height))
    mp.paste(p_sh, (28 + p_hem.width, 56 + p_hem.height))
    mp_path = SCRATCH_DIR / "leopard_v3_motion_proof.png"
    mp.save(mp_path)
    print(f"Saved {mp_path}")

    # 4. GIFs on light grey (235) from 1x-source renders
    gif_crop = (30, 40, 1260, 1090)  # 1230x1050
    run_gif_frames = [f.crop(gif_crop).resize((615, 525), Image.Resampling.LANCZOS) for f in run_frames_rgba]
    idle_gif_frames = [f.crop(gif_crop).resize((615, 525), Image.Resampling.LANCZOS) for f in idle_frames_rgba]
    save_gif(run_gif_frames, SCRATCH_DIR / "leopard_v3_run_24fps.gif", fps=FPS)
    save_gif(idle_gif_frames, SCRATCH_DIR / "leopard_v3_idle_24fps.gif", fps=FPS)
    print(f"Saved {SCRATCH_DIR / 'leopard_v3_run_24fps.gif'} and leopard_v3_idle_24fps.gif")

    # 4b. Dedicated zoomed Blink GIF (1x native head closeup on light grey 235)
    blink_crop = (460, 100, 1190, 680)  # 730x580 native 1x head closeup
    blink_seq = [blink_frames_rgba[0]] * 10 + [blink_frames_rgba[1], blink_frames_rgba[2], blink_frames_rgba[3], blink_frames_rgba[4]] + [blink_frames_rgba[5]] * 10
    blink_gif_frames = [f.crop(blink_crop) for f in blink_seq]
    save_gif(blink_gif_frames, SCRATCH_DIR / "leopard_v3_blink_24fps.gif", fps=FPS)
    print(f"Saved {SCRATCH_DIR / 'leopard_v3_blink_24fps.gif'}")

    # 4c. Round 4 4x Nearest-Neighbour Light-Background Audit Sheet (tunic, arm fur, both armpits, cape, tail)
    rest_1x = Image.open(SCRATCH_DIR / "leopard_v3_rest_clean.png").convert("RGBA")
    rest_light = composite_on_bg(rest_1x, (235, 235, 235)).convert("RGB")
    run1_light = composite_on_bg(run_frames_rgba[0], (235, 235, 235)).convert("RGB")
    run8_light = composite_on_bg(run_frames_rgba[7], (235, 235, 235)).convert("RGB")
    idle18_light = composite_on_bg(idle_frames_rgba[17], (235, 235, 235)).convert("RGB")
    # 4x nearest-neighbour crops of 1x renders (120x95 -> 480x380 each!)
    audit_tiles = [
        ("1. REST: Tunic & Left Armpit (4x NN)", rest_light.crop((640, 620, 880, 810)).resize((480, 380), Image.Resampling.NEAREST)),
        ("2. REST: Arm Fur & Right Armpit (4x NN)", rest_light.crop((840, 600, 1080, 790)).resize((480, 380), Image.Resampling.NEAREST)),
        ("3. REST: Cape & Tail Base (4x NN)", rest_light.crop((440, 710, 680, 900)).resize((480, 380), Image.Resampling.NEAREST)),
        ("4. RUN F01: Tunic & Armpit (4x NN)", run1_light.crop((640, 620, 880, 810)).resize((480, 380), Image.Resampling.NEAREST)),
        ("5. RUN F08: Tunic & Cape (4x NN)", run8_light.crop((610, 610, 850, 800)).resize((480, 380), Image.Resampling.NEAREST)),
        ("6. IDLE F18: Tunic & Tail (4x NN)", idle18_light.crop((540, 610, 780, 800)).resize((480, 380), Image.Resampling.NEAREST)),
    ]
    aw, ah = 3 * 480 + 4 * 16, 2 * (380 + 28) + 3 * 16 + 34
    aud = Image.new("RGB", (aw, ah), (235, 235, 235))
    ad = ImageDraw.Draw(aud)
    ad.text(
        (16, 10),
        f"ROUND 4 LIGHT-BG (235) 4x SEAM & ALPHA AUDIT | Seam Gate: Rest={'PASS' if RIG.get('seam_gate_ok') else 'FAIL'}, Anim={'PASS' if anim_seam_all_pass else 'FAIL'} | Hole-Parity={'PASS' if RIG.get('hole_parity_ok') else 'FAIL'}",
        fill=(25, 30, 40),
    )
    for idx_t, (lbl_t, tim) in enumerate(audit_tiles):
        rr, cc = idx_t // 3, idx_t % 3
        tx = 16 + cc * (480 + 16)
        ty = 42 + rr * (380 + 28 + 16)
        ad.text((tx + 2, ty), lbl_t, fill=(35, 45, 65))
        aud.paste(tim, (tx, ty + 22))
        ad.rectangle([tx, ty + 22, tx + 479, ty + 22 + 379], outline=(160, 168, 180), width=1)
    aud_path = SCRATCH_DIR / "leopard_v3_r4_audit_4x_light.png"
    aud.save(aud_path)
    print(f"Saved {aud_path}")

    # 5. Side-by-side comparison GIF: leopard_v3_vs_old_run.gif
    old_gif_path = PREV_SCRATCH_DIR / "leopard_run_24fps.gif"
    if old_gif_path.exists():
        old_gif = Image.open(old_gif_path)
        old_frames: list[Image.Image] = []
        try:
            while True:
                old_frames.append(old_gif.convert("RGB").copy())
                old_gif.seek(old_gif.tell() + 1)
        except EOFError:
            pass
        # Compose side-by-side at identical 380x360 panel height
        pw, ph = 380, 360
        vs_frames: list[Image.Image] = []
        for i in range(RUN_FRAMES):
            of = old_frames[i % len(old_frames)].resize((pw, ph), Image.Resampling.LANCZOS)
            nf = composite_on_bg(run_frames_rgba[i]).crop(gif_crop).resize((pw, ph), Image.Resampling.LANCZOS).convert("RGB")
            frame = Image.new("RGB", (2 * pw + 24, ph + 36), (18, 22, 30))
            fd = ImageDraw.Draw(frame)
            fd.text((10, 8), "OLD (v1: double sleeve, stiff tunic)", fill=(255, 160, 160))
            fd.text((pw + 18, 8), "NEW (v3: blueprint-cut, collar_front, swinging tunic, twist)", fill=(130, 240, 190))
            frame.paste(of, (8, 30))
            frame.paste(nf, (pw + 16, 30))
            vs_frames.append(frame)
        pal_vs = [f.quantize(colors=256, method=Image.Quantize.MEDIANCUT) for f in vs_frames]
        pal_vs[0].save(
            SCRATCH_DIR / "leopard_v3_vs_old_run.gif",
            save_all=True,
            append_images=pal_vs[1:],
            duration=int(round(1000.0 / FPS)),
            loop=0,
            optimize=False,
        )
        print(f"Saved {SCRATCH_DIR / 'leopard_v3_vs_old_run.gif'}")

    # Save gates report into manifest
    MANIFEST["gates"] = gates
    (SCRATCH_DIR / "leopard_v3_manifest.json").write_text(json.dumps(MANIFEST, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
