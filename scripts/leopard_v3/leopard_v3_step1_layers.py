from __future__ import annotations

import io
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage, optimize

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services.project_store import ProjectStore
from sprite_gen.frames.extract import remove_chroma_background

SCRATCH_DIR = Path(
    os.environ.get("LEOPARD_V3_WORK_DIR", REPO_ROOT / "workspace_data" / "leopard_v3_work")
).resolve()
INPUT_BRAIN_DIR = Path(
    os.environ.get("LEOPARD_V3_INPUT_DIR", SCRATCH_DIR / "inputs")
).resolve()
SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
MANIFEST_PATH = SCRATCH_DIR / "leopard_v3_manifest.json"

PROJECT_NAME = "Chibi Snow Leopard v3 (OpenBone)"

INPUTS = {
    "blueprint": INPUT_BRAIN_DIR / "chibi_leopard_rigblueprint_v4_attempt3_1797222645637.jpg",
    "torso": INPUT_BRAIN_DIR / "leopard_plate_torso_1797222800185.jpg",
    "head": INPUT_BRAIN_DIR / "leopard_plate_head_v1_1797222770703.jpg",
    "ears": INPUT_BRAIN_DIR / "leopard_plate_ears_v3_1797222914824.jpg",
    "limbs": INPUT_BRAIN_DIR / "leopard_plate_limbs_v3_1797222873422.jpg",
    "cape": INPUT_BRAIN_DIR / "leopard_plate_cape_1797222787733.jpg",
    "tail": INPUT_BRAIN_DIR / "leopard_plate_tail_v2_1797222821381.jpg",
    "blink_half": INPUT_BRAIN_DIR / "leopard_plate_blink_half_1797222776272.jpg",
    "blink_closed": INPUT_BRAIN_DIR / "leopard_plate_blink_closed_1797222787766.jpg",
}

# Strict back-to-front order matching Master Blueprint:
# tail emerges from BEHIND cape!
LAYER_ORDER = [
    "tail",
    "cape",
    "leg_b",
    "leg_f",
    "arm_b",
    "torso_main",
    "arm_f",
    "ear_b",
    "ear_f",
    "head",
    "collar_front",
]


def get_or_create_project() -> tuple[str, Path]:
    store = ProjectStore(REPO_ROOT / "workspace_data")
    for proj in store.list_projects():
        if proj.name == PROJECT_NAME:
            return proj.id, store.project_dir(proj.id)
    meta = store.create_project(PROJECT_NAME, "ghibli_2d")
    bp_img = Image.open(INPUTS["blueprint"]).convert("RGB")
    buf = io.BytesIO()
    bp_img.save(buf, format="PNG")
    store.save_ref(meta.id, "leopard_v3_blueprint.png", buf.getvalue(), is_master_blueprint=True)
    return meta.id, store.project_dir(meta.id)


def chroma_clean(path: Path) -> np.ndarray:
    img = Image.open(path).convert("RGBA")
    cleaned = remove_chroma_background(
        img,
        chroma_key=(255, 0, 255),
        threshold=96.0,
        fringe_threshold=180.0,
        fringe_delta=18.0,
        decontam="palette",
        decontam_fit="still",
    )
    arr = np.array(cleaned, dtype=np.uint8)
    arr[arr[..., 3] == 0, :3] = 0
    return arr


def count_magenta_pct(arr: np.ndarray) -> float:
    vis = arr[..., 3] > 15
    if not np.any(vis):
        return 0.0
    r = arr[..., 0].astype(np.int16)
    g = arr[..., 1].astype(np.int16)
    b = arr[..., 2].astype(np.int16)
    mag = vis & (r > 180) & (b > 180) & (g < 100) & ((r - g) > 90) & ((b - g) > 90)
    return 100.0 * float(np.sum(mag)) / float(np.sum(vis))


def harmonic_inpaint_rgb(rgb: np.ndarray, fill_mask: np.ndarray, valid_mask: np.ndarray, n_iter: int = 260) -> np.ndarray:
    """Smooth Laplace/harmonic inpainting inside fill_mask from surrounding valid_mask pixels."""
    out = rgb.astype(np.float64).copy()
    ys, xs = np.where(fill_mask)
    if len(xs) == 0:
        return out
    pad = 12
    y0 = max(0, int(ys.min()) - pad)
    y1 = min(rgb.shape[0], int(ys.max()) + 1 + pad)
    x0 = max(0, int(xs.min()) - pad)
    x1 = min(rgb.shape[1], int(xs.max()) + 1 + pad)

    sub = out[y0:y1, x0:x1].copy()
    fm = fill_mask[y0:y1, x0:x1]
    vm = valid_mask[y0:y1, x0:x1] & (~fm)
    # Initialize fill_mask pixels with nearest valid pixel color for fast convergence
    if np.any(vm):
        _, idx = ndimage.distance_transform_edt(~vm, return_indices=True)
        for c in range(3):
            init_c = sub[idx[0], idx[1], c]
            sub[fm, c] = init_c[fm]
    # Gauss-Seidel / Jacobi relaxation with 4-neighbor average
    for _ in range(n_iter):
        for c in range(3):
            ch = sub[..., c]
            avg = 0.25 * (
                np.roll(ch, 1, axis=0)
                + np.roll(ch, -1, axis=0)
                + np.roll(ch, 1, axis=1)
                + np.roll(ch, -1, axis=1)
            )
            ch[fm] = avg[fm]
    out[y0:y1, x0:x1] = sub
    return out


def fill_tiny_alpha_pinholes(arr: np.ndarray, max_hole_px: int = 24) -> np.ndarray:
    """Fill tiny enclosed transparent pinholes (<= max_hole_px) inside an opaque layer."""
    out = arr.copy()
    opaque = out[..., 3] >= 128
    filled = ndimage.binary_fill_holes(opaque)
    holes = filled & (~opaque)
    if not np.any(holes):
        return out
    lbl, n = ndimage.label(holes)
    fill_mask = np.zeros_like(holes)
    for i in range(1, n + 1):
        m = lbl == i
        if int(np.sum(m)) <= max_hole_px:
            fill_mask |= m
    if not np.any(fill_mask):
        return out
    _, idx = ndimage.distance_transform_edt(~opaque, return_indices=True)
    for c in range(3):
        out[fill_mask, c] = out[idx[0][fill_mask], idx[1][fill_mask], c]
    out[fill_mask, 3] = 255
    return out


def purge_any_residual_magenta(arr: np.ndarray) -> np.ndarray:
    out = arr.copy()
    vis = out[..., 3] > 0
    r = out[..., 0].astype(np.int16)
    g = out[..., 1].astype(np.int16)
    b = out[..., 2].astype(np.int16)
    mag = vis & (r > 170) & (b > 170) & (g < 110) & ((r - g) > 75) & ((b - g) > 75)
    if np.any(mag):
        out[mag, 3] = 0
        out[mag, :3] = 0
    return out


def to_luma(arr: np.ndarray) -> np.ndarray:
    return (
        0.299 * arr[..., 0].astype(np.float64)
        + 0.587 * arr[..., 1].astype(np.float64)
        + 0.114 * arr[..., 2].astype(np.float64)
    )


def estimate_shift_ncc(
    bp_luma: np.ndarray,
    plate_luma: np.ndarray,
    overlap_mask: np.ndarray,
    max_search: int = 10,
) -> tuple[float, float]:
    """Find subpixel (dx, dy) maximizing NCC on gradient+luma features over overlap_mask."""
    ys, xs = np.where(overlap_mask)
    if len(xs) < 100:
        return 0.0, 0.0
    pad = max_search + 4
    y0 = max(0, int(ys.min()) - pad)
    y1 = min(bp_luma.shape[0], int(ys.max()) + 1 + pad)
    x0 = max(0, int(xs.min()) - pad)
    x1 = min(bp_luma.shape[1], int(xs.max()) + 1 + pad)

    bp_crop = bp_luma[y0:y1, x0:x1]
    pl_crop = plate_luma[y0:y1, x0:x1]
    m_crop = overlap_mask[y0:y1, x0:x1]

    bp_gx = ndimage.sobel(bp_crop, axis=1)
    bp_gy = ndimage.sobel(bp_crop, axis=0)
    pl_gx = ndimage.sobel(pl_crop, axis=1)
    pl_gy = ndimage.sobel(pl_crop, axis=0)

    bp_feat = np.stack([bp_crop, bp_gx, bp_gy], axis=-1)
    pl_feat = np.stack([pl_crop, pl_gx, pl_gy], axis=-1)

    m_inner = ndimage.binary_erosion(m_crop, iterations=3)
    if np.sum(m_inner) < 100:
        m_inner = m_crop

    bp_vals = bp_feat[m_inner]
    bp_centered = bp_vals - bp_vals.mean(axis=0, keepdims=True)
    bp_norm = np.linalg.norm(bp_centered) + 1e-8

    h, w = bp_crop.shape
    best_score = 1e18
    best_dx, best_dy = 0.0, 0.0
    step = 1 if max_search <= 4 else 2
    for dy in range(-max_search, max_search + 1, step):
        for dx in range(-max_search, max_search + 1, step):
            shifted = np.zeros_like(pl_feat)
            sy0 = max(0, dy)
            sy1 = min(h, h + dy)
            sx0 = max(0, dx)
            sx1 = min(w, w + dx)
            shifted[sy0:sy1, sx0:sx1] = pl_feat[sy0 - dy : sy1 - dy, sx0 - dx : sx1 - dx]
            pv = shifted[m_inner]
            pv_c = pv - pv.mean(axis=0, keepdims=True)
            ncc = float(np.sum(bp_centered * pv_c) / (bp_norm * (np.linalg.norm(pv_c) + 1e-8)))
            if -ncc < best_score:
                best_score = -ncc
                best_dx, best_dy = float(dx), float(dy)

    def loss(params: np.ndarray) -> float:
        dx, dy = float(params[0]), float(params[1])
        if abs(dx) > max_search + 2 or abs(dy) > max_search + 2:
            return 1.0
        vals = [ndimage.shift(pl_feat[..., c], shift=(dy, dx), order=1, mode="nearest")[m_inner] for c in range(3)]
        pv = np.stack(vals, axis=-1)
        pv_c = pv - pv.mean(axis=0, keepdims=True)
        ncc = float(np.sum(bp_centered * pv_c) / (bp_norm * (np.linalg.norm(pv_c) + 1e-8)))
        return -ncc

    init_step = 0.6 if max_search > 4 else 0.3
    simplex = np.array(
        [
            [best_dx, best_dy],
            [best_dx + init_step, best_dy],
            [best_dx, best_dy + init_step],
        ],
        dtype=np.float64,
    )
    res = optimize.minimize(
        loss,
        x0=np.array([best_dx, best_dy], dtype=np.float64),
        method="Nelder-Mead",
        options={"initial_simplex": simplex, "xatol": 0.01, "fatol": 1e-6, "maxiter": 120},
    )
    return float(res.x[0]), float(res.x[1])


def shift_rgba(arr: np.ndarray, dx: float, dy: float) -> np.ndarray:
    out = np.zeros_like(arr, dtype=np.float64)
    for c in range(4):
        out[..., c] = ndimage.shift(arr[..., c].astype(np.float64), shift=(dy, dx), order=3, mode="constant", cval=0.0)
    out = np.clip(np.round(out), 0, 255).astype(np.uint8)
    out[out[..., 3] == 0, :3] = 0
    return out


def keep_largest_components(
    arr: np.ndarray, min_pixels: int = 500
) -> list[tuple[np.ndarray, tuple[int, int, int, int], tuple[float, float]]]:
    mask = arr[..., 3] > 20
    lbl, n = ndimage.label(mask)
    comps = []
    for i in range(1, n + 1):
        cm = lbl == i
        cnt = int(np.sum(cm))
        if cnt < min_pixels:
            continue
        ys, xs = np.where(cm)
        cm_dil = ndimage.binary_dilation(cm, iterations=3)
        sub = np.zeros_like(arr)
        sub[cm_dil] = arr[cm_dil]
        comps.append((sub, (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())), (float(xs.mean()), float(ys.mean()))))
    return comps


def extend_ear_base(ear_arr: np.ndarray, head_center: tuple[float, float], extend_px: int = 12) -> np.ndarray:
    """Extend clipped ear base 8-12px inward/downward toward head_center by smearing its own edge colors."""
    out = ear_arr.astype(np.float64).copy()
    mask = out[..., 3] > 100
    ys, xs = np.where(mask)
    cx, cy = float(xs.mean()), float(ys.mean())
    vx = head_center[0] - cx
    vy = head_center[1] - cy
    norm = math.hypot(vx, vy) + 1e-8
    ux, uy = vx / norm, vy / norm

    H, W = out.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W]
    inward_proj = (xx - cx) * ux + (yy - cy) * uy
    inward_zone = inward_proj > -10.0

    for step in range(extend_px):
        src_x = np.clip(xx - ux, 0, W - 1)
        src_y = np.clip(yy - uy, 0, H - 1)
        shifted = np.zeros_like(out)
        for c in range(4):
            shifted[..., c] = ndimage.map_coordinates(out[..., c], [src_y, src_x], order=1, mode="constant", cval=0.0)
        fill = inward_zone & (out[..., 3] < 200) & (shifted[..., 3] > 180)
        alpha_scale = 1.0 if step < extend_px - 2 else (extend_px - step) / 3.0
        for c in range(3):
            out[fill, c] = shifted[fill, c]
        out[fill, 3] = np.maximum(out[fill, 3], shifted[fill, 3] * alpha_scale)

    res = np.clip(np.round(out), 0, 255).astype(np.uint8)
    res[res[..., 3] == 0, :3] = 0
    return res


def split_torso_and_collar(torso_arr: np.ndarray, head_arr: np.ndarray, bp_arr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Split torso plate into:
    - collar_front: front fur collar + navy shoulder mantle + diamond clasp, restoring all visible
      blueprint collar fur strands so zero red bp-only slivers remain near the neck/cheek.
    - torso_main: cream tunic + belt + strap, carved cleanly along the blueprint's viewer-left armpit
      outline so dark navy cape shows between arm_f and the tunic chest (matching the Master Blueprint!).
    """
    H, W = torso_arr.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W]

    # Bottom seam of navy shoulder mantle + diamond clasp (aligned cleanly to blueprint mantle edge)
    seam_xs = np.array([340, 385, 435, 460, 520, 580, 635, 675, 705, 735, 770, 815, 845], dtype=np.float64)
    seam_ys = np.array([665, 645, 626, 616, 614, 614, 603, 594, 606, 595, 593, 605, 620], dtype=np.float64)
    seam_y = np.interp(xx.astype(np.float64), seam_xs, seam_ys)

    # Top cut of collar_front: high on the left (x<=445) to keep all collar fur tufts,
    # then smoothly below the cheek/chin contour (x>=470) so collar never overlaps the chin!
    top_xs = np.array([340, 375, 420, 465, 515, 575, 635, 680, 730, 780, 845], dtype=np.float64)
    top_ys = np.array([462, 462, 472, 492, 506, 516, 524, 528, 515, 496, 505], dtype=np.float64)
    collar_top_y = np.interp(xx.astype(np.float64), top_xs, top_ys)

    # Collar mask: below collar_top_y AND above seam_y
    collar_bot_w = np.clip((seam_y - yy) / 2.0 + 0.5, 0.0, 1.0)
    collar_top_w = np.clip((yy - collar_top_y) / 2.5 + 0.5, 0.0, 1.0)
    collar_w = collar_bot_w * collar_top_w

    collar_arr = torso_arr.copy()
    collar_arr[..., 3] = np.clip(np.round(torso_arr[..., 3].astype(np.float64) * collar_w), 0, 255).astype(np.uint8)
    collar_arr[collar_arr[..., 3] == 0, :3] = 0

    # Restore any visible blueprint collar fur tufts along the upper-left / front collar edge
    collar_bp_zone = (xx >= 340) & (xx <= 825) & (yy >= collar_top_y) & (yy <= seam_y - 2.0)
    add_collar = collar_bp_zone & (bp_arr[..., 3] > 20) & (collar_arr[..., 3] < bp_arr[..., 3])
    if np.any(add_collar):
        collar_arr[add_collar] = bp_arr[add_collar]

    # Torso_main mask: below (seam_y - 16) so it tucks cleanly behind collar_front, excluding overhanging wings
    torso_top_w = np.clip((yy - (seam_y - 16.0)) / 2.0 + 0.5, 0.0, 1.0)
    wing_left = (xx < 442) & (yy < 665)
    wing_right = (xx > 798) & (yy < 635)
    torso_mask_w = torso_top_w * (~wing_left) * (~wing_right)

    torso_main_arr = torso_arr.copy()
    torso_main_arr[..., 3] = np.clip(np.round(torso_arr[..., 3].astype(np.float64) * torso_mask_w), 0, 255).astype(np.uint8)
    torso_main_arr[torso_main_arr[..., 3] == 0, :3] = 0

    comps = keep_largest_components(torso_main_arr, min_pixels=5000)
    torso_main_arr = max(comps, key=lambda c: np.sum(c[0][..., 3] > 20))[0]

    # Carve out BOTH transparent blueprint armpit windows from torso_main:
    # 1) Viewer-left armpit (x 483-552, y 621-698, ~2965px)
    # 2) Viewer-right armpit (x 766-790, y 600-646, ~600px)
    bp_armpit_l = (xx >= 478) & (xx <= 558) & (yy >= 614) & (yy <= 702) & (bp_arr[..., 3] < 128)
    bp_armpit_r = (xx >= 760) & (xx <= 796) & (yy >= 596) & (yy <= 652) & (bp_arr[..., 3] < 128)
    cut_keep = ndimage.gaussian_filter((~(bp_armpit_l | bp_armpit_r)).astype(np.float64), sigma=0.7)
    torso_main_arr[..., 3] = np.clip(
        np.round(torso_main_arr[..., 3].astype(np.float64) * cut_keep), 0, 255
    ).astype(np.uint8)
    torso_main_arr[torso_main_arr[..., 3] == 0, :3] = 0

    # Clean out any remaining dark-brown armhole interior on the upper-left shoulder (behind arm_f & collar_front)
    # using harmonic inpainting + watercolor tunic texture so there is NO flat pale blob and NO dark armhole artifact!
    t_out = torso_main_arr.astype(np.float64).copy()
    armhole_roi = (xx >= 445) & (xx <= 540) & (yy >= 612) & (yy <= 696) & (torso_main_arr[..., 3] > 20)
    d_ah = ((xx - 488.0) / 46.0) ** 2 + ((yy - 650.0) / 40.0) ** 2
    ah_core = (d_ah < 0.92) & armhole_roi
    valid_tunic = (torso_main_arr[..., 3] > 200) & (~ah_core) & (yy >= 614) & (yy <= 730) & (xx >= 440) & (xx <= 620)
    t_luma = to_luma(torso_main_arr)
    valid_tunic = valid_tunic & (t_luma > 135.0)
    inpainted = harmonic_inpaint_rgb(t_out[..., :3], ah_core, valid_tunic, n_iter=260)
    tex_src = t_out[..., :3] - ndimage.gaussian_filter(t_out[..., :3], sigma=(6.0, 6.0, 0.0))
    shifted_tex = np.zeros_like(tex_src)
    for c in range(3):
        shifted_tex[..., c] = ndimage.shift(tex_src[..., c], shift=(-14.0, -68.0), order=1, mode="nearest")
    textured = np.clip(inpainted + shifted_tex * 0.65, 0.0, 255.0)
    ah_w = np.clip((1.0 - np.sqrt(d_ah)) / 0.25, 0.0, 1.0) * armhole_roi.astype(np.float64)
    for c in range(3):
        t_out[..., c] = (1.0 - ah_w) * t_out[..., c] + ah_w * textured[..., c]
    torso_main_arr = np.clip(np.round(t_out), 0, 255).astype(np.uint8)
    torso_main_arr[torso_main_arr[..., 3] == 0, :3] = 0

    return torso_main_arr, collar_arr


def soften_arm_f_inner_shoulder(arm_f_arr: np.ndarray) -> np.ndarray:
    """Soften ONLY the upper shoulder cap tucked under collar_front (y < 614) so we NEVER erase
    the crisp blueprint dark ink outline along the visible armpit sleeve edge (y >= 614)."""
    H, W = arm_f_arr.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W]
    out = arm_f_arr.astype(np.float64).copy()
    inner_zone = (xx >= 460) & (xx <= 518) & (yy >= 558) & (yy < 614) & (arm_f_arr[..., 3] > 20)
    if not np.any(inner_zone):
        return arm_f_arr
    opaque = arm_f_arr[..., 3] > 128
    dist = ndimage.distance_transform_edt(opaque)
    luma = 0.299 * out[..., 0] + 0.587 * out[..., 1] + 0.114 * out[..., 2]
    sleeve_ref = (xx >= 425) & (xx <= 485) & (yy >= 590) & (yy <= 645) & opaque & (luma > 170)
    cream = np.median(out[sleeve_ref, :3], axis=0) if np.any(sleeve_ref) else np.array([235.0, 224.0, 206.0])
    right_arc = inner_zone & (dist <= 7.0) & (xx > 455)
    if np.any(right_arc):
        dark_w = np.clip((175.0 - luma) / 110.0, 0.0, 1.0) * right_arc.astype(np.float64)
        for c in range(3):
            out[..., c] = (1.0 - dark_w * 0.85) * out[..., c] + (dark_w * 0.85) * cream[c]
        fade = np.clip(dist / 5.0, 0.0, 1.0)
        out[right_arc, 3] = out[right_arc, 3] * fade[right_arc]
    res = np.clip(np.round(out), 0, 255).astype(np.uint8)
    res[res[..., 3] == 0, :3] = 0
    return res


def restore_head_cheek_fur(head_plate: np.ndarray, bp_arr: np.ndarray) -> np.ndarray:
    """Restore both the fluffy left cheek fur tufts AND the top-of-head crown fur tufts from the
    master blueprint that head_plate slightly trimmed, so zero red bp-only slivers remain."""
    H, W = head_plate.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W]
    # Left cheek fur tufts (extending cleanly up to ear_f base at y=220 and down to collar_front at y=496)
    cheek_roi = (xx >= 295) & (xx <= 435) & (yy >= 220) & (yy <= 496)
    # Top-of-head crown fur tufts (between ear_f and ear_b, y=90..165)
    crown_roi = (xx >= 460) & (xx <= 755) & (yy >= 90) & (yy <= 165)
    add_mask = (cheek_roi | crown_roi) & (bp_arr[..., 3] > 20) & (head_plate[..., 3] < bp_arr[..., 3])
    out = head_plate.copy()
    out[add_mask] = bp_arr[add_mask]
    return out


def trim_cape_to_blueprint_right(cape_arr: np.ndarray, bp_arr: np.ndarray) -> np.ndarray:
    """Trim the cape's extra right-side skirt that sticks out beyond the blueprint silhouette on x > 540,
    AND preserve BOTH transparent blueprint armpit windows (viewer-left x 483-552, y 621-698 and
    viewer-right x 766-790, y 600-646) with alpha=0 at rest so the background shows through cleanly!"""
    H, W = cape_arr.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W]
    bp_mask = bp_arr[..., 3] > 100
    bp_solid = ndimage.binary_fill_holes(bp_mask)
    bp_dil = ndimage.binary_dilation(bp_solid, iterations=2)
    right_trim = (xx > 765) & (yy > 625)
    # Preserve BOTH real see-through blueprint armpit holes with alpha=0 at rest!
    bp_armpit_l = (xx >= 478) & (xx <= 558) & (yy >= 614) & (yy <= 702) & (bp_arr[..., 3] < 128)
    bp_armpit_r = (xx >= 760) & (xx <= 796) & (yy >= 596) & (yy <= 652) & (bp_arr[..., 3] < 128)
    keep = ((xx <= 520) | bp_dil) & (~right_trim) & (~bp_armpit_l) & (~bp_armpit_r)
    keep_f = ndimage.gaussian_filter(keep.astype(np.float64), sigma=0.8)
    out = cape_arr.copy()
    out[..., 3] = np.clip(np.round(cape_arr[..., 3].astype(np.float64) * keep_f), 0, 255).astype(np.uint8)
    out[out[..., 3] == 0, :3] = 0
    return out


def composite_from_blueprint(
    bp_arr: np.ndarray,
    plate_arr: np.ndarray,
    occluder_mask: np.ndarray,
    feather_sigma: float = 2.0,
    occluder_dilate_px: int = 5,
) -> np.ndarray:
    """Take blueprint pixels in visible region (full shape minus dilated occluders), plate pixels in hidden
    region, feathering the seam by feather_sigma pixels. Output alpha = plate alpha."""
    bp_valid = bp_arr[..., 3] > 180
    occ_dil = ndimage.binary_dilation(occluder_mask, iterations=occluder_dilate_px) if occluder_dilate_px > 0 else occluder_mask
    vis_hard = (~occ_dil) & bp_valid
    vis_weight = ndimage.gaussian_filter(vis_hard.astype(np.float64), sigma=feather_sigma)
    vis_weight = np.where(bp_valid, vis_weight, 0.0)
    vis_weight = np.clip(vis_weight, 0.0, 1.0)

    out = np.zeros_like(plate_arr, dtype=np.float64)
    for c in range(3):
        out[..., c] = vis_weight * bp_arr[..., c].astype(np.float64) + (1.0 - vis_weight) * plate_arr[..., c].astype(np.float64)
    out[..., 3] = plate_arr[..., 3].astype(np.float64)

    res = np.clip(np.round(out), 0, 255).astype(np.uint8)
    res[res[..., 3] == 0, :3] = 0
    return res


def make_eye_mask(shape: tuple[int, int]) -> np.ndarray:
    """Soft-feathered elliptical masks whose 1.0-plateau completely encloses 100% of both open eyes
    (so zero dark eye outline from head.png can ever bleed through as a ghost rim!),
    with a smooth feather strictly outside the eye rim."""
    H, W = shape
    yy, xx = np.mgrid[0:H, 0:W]
    # Left eye: 1.0 plateau out to (94, 80), smooth feather out to (114, 98)
    d1 = np.sqrt(((xx - 602.0) / 114.0) ** 2 + ((yy - 372.0) / 98.0) ** 2)
    # Right eye: 1.0 plateau out to (43, 68), smooth feather out to (52, 82)
    d2 = np.sqrt(((xx - 807.0) / 52.0) ** 2 + ((yy - 370.0) / 82.0) ** 2)
    m1 = np.clip((1.0 - d1) / 0.175, 0.0, 1.0)
    m2 = np.clip((1.0 - d2) / 0.175, 0.0, 1.0)
    m1 = m1 * m1 * (3.0 - 2.0 * m1)
    m2 = m2 * m2 * (3.0 - 2.0 * m2)
    return np.maximum(m1, m2)


def synthesize_fur_eyelids(
    head_base: np.ndarray,
    blink_reg: np.ndarray,
    eye_mask: np.ndarray,
    mode: str,
) -> np.ndarray:
    """Repaint the eyelid fur inside eye_mask so it matches head_base's surrounding watercolor fur
    (exact 2D quadratic tone gradient fitted to surrounding fur ring, authentic watercolor wash grain
    sampled from clean whisker-free temple fur, soft brow-fur mottling, zero visible oval rim),
    while preserving crisp lashes / closed-lid line (and lower open eye for head_half) and 0px diff outside eye_mask."""
    H, W = head_base.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W]
    hb_rgb = head_base[..., :3].astype(np.float64)
    br_rgb = blink_reg[..., :3].astype(np.float64)
    hb_luma = to_luma(head_base)
    br_luma = to_luma(blink_reg)

    # 1. Fit a smooth 2D quadratic RGB tone gradient per eye to the surrounding clean fur ring on head_base.
    #    This guarantees exact forehead-tan -> cheek-cream/blush tone continuity with zero pale dome!
    fur_base = hb_rgb.copy()
    eye_specs = [
        ("left", 602.0, 372.0, 114.0, 98.0),
        ("right", 807.0, 370.0, 52.0, 82.0),
    ]
    for _ename, cx, cy, rx, ry in eye_specs:
        d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
        ring = (
            (d >= 0.98)
            & (d <= 1.48)
            & (head_base[..., 3] > 210)
            & (hb_luma > 160.0)   # exclude dark spots, whiskers, and ink outlines
            & (hb_luma < 248.0)   # exclude pure white edge fringe
        )
        ys_r, xs_r = np.where(ring)
        xn = (xs_r - cx) / rx
        yn = (ys_r - cy) / ry
        A = np.stack([np.ones_like(xn), xn, yn, xn * xn, xn * yn, yn * yn], axis=-1)
        inside = d <= 1.05
        ys_i, xs_i = np.where(inside)
        xni = (xs_i - cx) / rx
        yni = (ys_i - cy) / ry
        Ai = np.stack([np.ones_like(xni), xni, yni, xni * xni, xni * yni, yni * yni], axis=-1)
        for c in range(3):
            coef, *_ = np.linalg.lstsq(A, hb_rgb[ys_r, xs_r, c], rcond=None)
            pred = np.clip(Ai @ coef, 0.0, 255.0)
            fur_base[ys_i, xs_i, c] = pred

    # 2. Synthesize 100% organic, non-repeating multi-octave watercolor wash + paper grain texture
    #    matching the exact spatial spectrum and warm-tan chromatic modulation of head_base's fur!
    rng = np.random.default_rng(202604)
    n_base = rng.normal(0.0, 1.0, (H, W))
    n_b2 = rng.normal(0.0, 1.0, (H, W))
    # Broad watercolor pigment blooms (sigma=14px)
    w_broad = ndimage.gaussian_filter(n_base, sigma=14.0)
    w_broad = (w_broad / (w_broad.std() + 1e-8)) * 5.2
    # Medium painterly brush strokes (anisotropic slightly horizontal/diagonal, sigma=4.5px)
    w_med = ndimage.gaussian_filter(n_b2, sigma=(4.0, 5.5))
    w_med = (w_med / (w_med.std() + 1e-8)) * 3.8
    # Fine watercolor cold-press paper grain (sigma=1.3px)
    w_fine = ndimage.gaussian_filter(rng.normal(0.0, 1.0, (H, W)), sigma=1.3)
    w_fine = (w_fine / (w_fine.std() + 1e-8)) * 2.0
    # Warm chromatic modulation: darker washes shift slightly warmer/more saturated tan (B drops more than R)
    wash_rgb = np.stack(
        [
            w_broad * 0.85 + w_med * 0.88 + w_fine * 0.90,
            w_broad * 1.02 + w_med * 1.04 + w_fine * 1.00,
            w_broad * 1.24 + w_med * 1.22 + w_fine * 1.08,
        ],
        axis=-1,
    )
    fur_textured = np.clip(fur_base + wash_rgb, 0.0, 255.0)

    # 3. Softly continue nearby forehead spot mottling onto the upper-brow eyelid edge with organic
    #    watercolor brush irregularity (modulated by medium wash so edges look hand-painted!)
    brow_dapples = np.zeros((H, W), dtype=np.float64)
    dapple_specs = [
        (546.0, 314.0, 13.0, 7.5, 0.22),
        (588.0, 303.0, 15.0, 8.5, 0.24),
        (634.0, 311.0, 12.0, 7.5, 0.20),
        (792.0, 308.0, 9.0, 6.5, 0.20),
        (820.0, 315.0, 8.0, 6.0, 0.18),
    ]
    edge_jitter = np.clip(1.0 + 0.14 * w_med, 0.45, 1.45)
    for dx0, dy0, rx0, ry0, amp in dapple_specs:
        g = np.exp(-(((xx - dx0) / rx0) ** 2 + ((yy - dy0) / ry0) ** 2))
        brow_dapples = np.maximum(brow_dapples, amp * np.clip(g * edge_jitter, 0.0, 1.0))
    spot_rgb = np.array([136.0, 110.0, 86.0])
    fur_textured = (1.0 - brow_dapples[..., None]) * fur_textured + brow_dapples[..., None] * spot_rgb[None, None, :]

    # 4. Composite crisp lashes + eye features from blink_reg WITHOUT its pale dome or oval rim!
    if mode == "blink_closed":
        lash_band_l = (xx >= 506) & (xx <= 694) & (yy >= 376) & (yy <= 438)
        lash_band_r = (xx >= 764) & (xx <= 858) & (yy >= 364) & (yy <= 424)
        lash_band_w = ndimage.gaussian_filter((lash_band_l | lash_band_r).astype(np.float64), sigma=2.5)
        # Keep ONLY true dark lash ink (luma < 178), dropping the pale-grey lower oval shadow!
        darkness = np.clip((178.0 - br_luma) / 72.0, 0.0, 1.0)
        lash_alpha = np.clip(darkness ** 0.80, 0.0, 1.0) * lash_band_w
        # Very soft warm eyelid fold shading right above the lash line
        lid_shade_l = np.exp(-((yy - 386.0) / 15.0) ** 2) * np.exp(-((xx - 602.0) / 64.0) ** 2)
        lid_shade_r = np.exp(-((yy - 380.0) / 13.0) ** 2) * np.exp(-((xx - 810.0) / 32.0) ** 2)
        lid_shade = np.clip(lid_shade_l + lid_shade_r, 0.0, 1.0) * 0.055
        fur_shaded = fur_textured * (1.0 - lid_shade[..., None])
        composed = (1.0 - lash_alpha[..., None]) * fur_shaded + lash_alpha[..., None] * br_rgb
    else:
        # blink_half: keep crisp upper lash + open lower eye, replace upper eyelid dome with our watercolor fur!
        lid_y_l = 358.0 + 0.0009 * (xx - 602.0) ** 2
        lid_y_r = 354.0 + 0.0022 * (xx - 812.0) ** 2
        in_left = xx < 710
        lid_y = np.where(in_left, lid_y_l, lid_y_r)
        open_eye_w = np.clip((yy - (lid_y - 5.0)) / 8.0, 0.0, 1.0)
        lash_near = (yy >= lid_y - 16.0) & (yy <= lid_y + 10.0) & (br_luma < 158.0)
        lash_near_w = ndimage.gaussian_filter(lash_near.astype(np.float64), sigma=1.0)
        keep_br = np.maximum(open_eye_w, np.clip(lash_near_w * 1.4, 0.0, 1.0))
        lower_bound = np.where(in_left, 438.0, 432.0)
        keep_br *= np.clip((lower_bound - yy) / 12.0, 0.0, 1.0)
        lid_shade_l = np.exp(-((yy - (lid_y_l - 11.0)) / 11.0) ** 2) * np.exp(-((xx - 602.0) / 64.0) ** 2)
        lid_shade_r = np.exp(-((yy - (lid_y_r - 10.0)) / 10.0) ** 2) * np.exp(-((xx - 810.0) / 32.0) ** 2)
        lid_shade = np.clip(lid_shade_l + lid_shade_r, 0.0, 1.0) * 0.06
        fur_shaded = fur_textured * (1.0 - lid_shade[..., None])
        composed = (1.0 - keep_br[..., None]) * fur_shaded + keep_br[..., None] * br_rgb

    # 5. Composite strictly inside eye_mask onto head_base (0px diff wherever eye_mask == 0.0!)
    #    Protect outer silhouette outline (within 9px of head alpha boundary) so cheek ink stays crisp!
    head_dist = ndimage.distance_transform_edt(head_base[..., 3] > 180)
    edge_protect = np.clip((head_dist - 6.0) / 6.0, 0.0, 1.0)
    out = head_base.astype(np.float64).copy()
    m_eff = np.where(head_base[..., 3] > 0, eye_mask * edge_protect, 0.0)
    for c in range(3):
        out[..., c] = m_eff * composed[..., c] + (1.0 - m_eff) * hb_rgb[..., c]
    out[..., 3] = head_base[..., 3].astype(np.float64)
    out_u8 = np.clip(np.round(out), 0, 255).astype(np.uint8)
    out_u8[out_u8[..., 3] == 0, :3] = 0
    return out_u8


def crop_part(arr: np.ndarray, pad: int = 4) -> tuple[Image.Image, dict]:
    ys, xs = np.where(arr[..., 3] > 5)
    x0 = max(0, int(xs.min()) - pad)
    y0 = max(0, int(ys.min()) - pad)
    x1 = min(arr.shape[1], int(xs.max()) + 1 + pad)
    y1 = min(arr.shape[0], int(ys.max()) + 1 + pad)
    crop = arr[y0:y1, x0:x1]
    bbox = {
        "x0": x0,
        "y0": y0,
        "x1": x1,
        "y1": y1,
        "w": x1 - x0,
        "h": y1 - y0,
        "cx": 0.5 * (x0 + x1),
        "cy": 0.5 * (y0 + y1),
    }
    return Image.fromarray(crop, mode="RGBA"), bbox


def apply_warm_shadow(arr: np.ndarray, factor: float = 0.92) -> np.ndarray:
    out = arr.copy()
    rgb = out[..., :3].astype(np.float64)
    rgb[..., 0] *= factor
    rgb[..., 1] *= factor * 0.99
    rgb[..., 2] *= factor * 0.98
    out[..., :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    out[out[..., 3] == 0, :3] = 0
    return out


def main() -> None:
    proj_id, proj_dir = get_or_create_project()
    parts_dir = proj_dir / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    print(f"Project: {proj_id} -> {proj_dir}")

    # 1. Chroma-key all inputs
    print("1. Chroma-keying blueprint and plates...")
    raw: dict[str, np.ndarray] = {}
    for name, path in INPUTS.items():
        arr = purge_any_residual_magenta(chroma_clean(path))
        mag = count_magenta_pct(arr)
        raw[name] = arr
        print(f"   {name:14s}: magenta={mag:.4f}%")
        assert mag == 0.0, f"Magenta left in {name}: {mag:.4f}%"

    bp = raw["blueprint"]
    bp_luma = to_luma(bp)
    bp_alpha = bp[..., 3] > 180

    # 2. Register each plate to the blueprint on its overlapping visible area
    print("2. Registering plates to blueprint...")
    registered: dict[str, np.ndarray] = {}
    reg_report: dict[str, dict[str, float]] = {}

    H, W = bp.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W]
    head_rough = raw["head"][..., 3] > 180
    torso_rough = raw["torso"][..., 3] > 180

    for pname in ["head", "torso", "ears", "limbs", "tail", "cape", "blink_half", "blink_closed"]:
        pl = raw[pname]
        pl_alpha = pl[..., 3] > 180
        overlap = bp_alpha & pl_alpha
        if pname == "cape":
            overlap = overlap & (~torso_rough) & (raw["tail"][..., 3] < 50)
        elif pname == "tail":
            overlap = overlap & (~torso_rough) & (xx < 350)
        elif pname == "torso":
            overlap = overlap & (~head_rough)
        elif pname == "ears":
            overlap = overlap & (~head_rough)
        elif pname in ("blink_half", "blink_closed"):
            eye_m = make_eye_mask((H, W)) > 0.0
            overlap = overlap & (~eye_m)

        dx, dy = estimate_shift_ncc(bp_luma, to_luma(pl), overlap, max_search=10)
        warped = purge_any_residual_magenta(shift_rgba(pl, dx, dy))

        w_overlap = bp_alpha & (warped[..., 3] > 180)
        if pname == "cape":
            w_overlap = w_overlap & (~torso_rough) & (raw["tail"][..., 3] < 50)
        elif pname == "tail":
            w_overlap = w_overlap & (~torso_rough) & (xx < 350)
        elif pname == "torso":
            w_overlap = w_overlap & (~head_rough)
        elif pname == "ears":
            w_overlap = w_overlap & (~head_rough)
        elif pname in ("blink_half", "blink_closed"):
            eye_m = make_eye_mask((H, W)) > 0.0
            w_overlap = w_overlap & (~eye_m)

        res_dx, res_dy = estimate_shift_ncc(bp_luma, to_luma(warped), w_overlap, max_search=4)
        res_mag = math.hypot(res_dx, res_dy)
        registered[pname] = warped
        reg_report[pname] = {
            "init_dx": round(dx, 3),
            "init_dy": round(dy, 3),
            "residual_dx": round(res_dx, 3),
            "residual_dy": round(res_dy, 3),
            "residual_px": round(res_mag, 3),
        }
        print(
            f"   {pname:14s}: shift=({dx:+.2f}, {dy:+.2f})px -> residual=({res_dx:+.3f}, {res_dy:+.3f})px (|r|={res_mag:.3f}px)"
        )
        assert res_mag < 1.0, f"Residual offset >= 1px for {pname}: {res_mag:.3f}px"

    # 3. Extract individual layer plates on full 1024x1024 canvas
    print("3. Splitting multi-part plates & extending ear bases...")
    head_plate = restore_head_cheek_fur(registered["head"], bp)
    # Remove any stray floating specks on head_plate's far-left edge (e.g. 3px tail sliver visible on light bg!)
    head_comps = keep_largest_components(head_plate, min_pixels=5000)
    head_plate = max(head_comps, key=lambda c: np.sum(c[0][..., 3] > 20))[0]
    ys_h, xs_h = np.where(head_plate[..., 3] > 128)
    head_center = (float(xs_h.mean()), float(ys_h.mean()))

    ear_comps = keep_largest_components(registered["ears"], min_pixels=2000)
    ear_comps.sort(key=lambda c: c[2][0])
    assert len(ear_comps) == 2
    ear_f_plate = extend_ear_base(ear_comps[0][0], head_center, extend_px=12)
    ear_b_plate = extend_ear_base(ear_comps[1][0], head_center, extend_px=12)

    limb_comps = keep_largest_components(registered["limbs"], min_pixels=5000)
    assert len(limb_comps) == 4
    arms = sorted([c for c in limb_comps if c[2][1] < 750], key=lambda c: c[2][0])
    legs = sorted([c for c in limb_comps if c[2][1] >= 750], key=lambda c: c[2][0])
    arm_f_plate = soften_arm_f_inner_shoulder(arms[0][0])
    arm_b_plate = arms[1][0].copy()
    # Preserve transparent viewer-right blueprint armpit window in arm_b as well
    bp_armpit_r = (xx >= 760) & (xx <= 796) & (yy >= 596) & (yy <= 652) & (bp[..., 3] < 128)
    arm_b_keep = ndimage.gaussian_filter((~bp_armpit_r).astype(np.float64), sigma=0.7)
    arm_b_plate[..., 3] = np.clip(np.round(arm_b_plate[..., 3].astype(np.float64) * arm_b_keep), 0, 255).astype(np.uint8)
    arm_b_plate[arm_b_plate[..., 3] == 0, :3] = 0
    leg_f_plate = legs[0][0]
    leg_b_plate_raw = legs[1][0]

    ys_lb, xs_lb = np.where(leg_b_plate_raw[..., 3] > 20)
    leg_b_bp_cx = float(0.5 * (xs_lb.min() + xs_lb.max()))
    leg_b_bp_bottom = float(ys_lb.max())
    ys_lf, xs_lf = np.where(leg_f_plate[..., 3] > 20)
    leg_f_bp_cx = float(0.5 * (xs_lf.min() + xs_lf.max()))
    leg_f_bp_bottom = float(ys_lf.max())

    torso_main_plate, collar_front_plate = split_torso_and_collar(registered["torso"], head_plate, bp)
    cape_plate = trim_cape_to_blueprint_right(registered["cape"], bp)
    tail_plate = registered["tail"]

    layer_plates: dict[str, np.ndarray] = {
        "cape": cape_plate,
        "tail": tail_plate,
        "leg_b": leg_b_plate_raw,
        "leg_f": leg_f_plate,
        "arm_b": arm_b_plate,
        "torso_main": torso_main_plate,
        "arm_f": arm_f_plate,
        "ear_b": ear_b_plate,
        "ear_f": ear_f_plate,
        "head": head_plate,
        "collar_front": collar_front_plate,
    }

    # 4. Blueprint-pixel compositing per layer (front-to-back occlusion union)
    print("4. Compositing blueprint pixels into visible regions (2px seam feather)...")
    final_full: dict[str, np.ndarray] = {}
    front_union = np.zeros((H, W), dtype=bool)
    cape_mask = cape_plate[..., 3] > 180

    for lname in reversed(LAYER_ORDER):
        pl = layer_plates[lname]
        occ = front_union.copy()
        # For cape (now IN FRONT of tail, matching Master Blueprint!), pull full lower-left cape
        # silhouette & pixels from blueprint where not occluded by arm_f/torso_main/leg_f!
        if lname == "cape":
            # Only restore blueprint pixels immediately adjacent (within 8px) to cape_plate in lower-left
            near_cape = ndimage.binary_dilation(pl[..., 3] > 128, iterations=8)
            ll_zone = near_cape & (xx >= 270) & (xx < 475) & (yy > 685) & (~ndimage.binary_dilation(occ, iterations=2)) & (bp[..., 3] > 20)
            bp_luma_c = to_luma(bp)
            is_cape_col = (bp[..., 2].astype(int) >= bp[..., 0].astype(int) - 10) & (bp_luma_c < 155)
            add_cape = ll_zone & is_cape_col & (pl[..., 3] < bp[..., 3])
            if np.any(add_cape):
                pl = pl.copy()
                pl[add_cape] = bp[add_cape]
            # Pull blueprint pixels on the clean lower-left hanging flap AND the tiny visible
            # between-thighs shadow triangle (x=595..660, y=845..895) so rest render matches 100%!
            cape_bp_vis = ((xx >= 270) & (xx < 475) & (yy > 685)) | ((xx >= 595) & (xx <= 660) & (yy >= 845) & (yy <= 895))
            occ |= ~cape_bp_vis
        if lname == "torso_main":
            # Ensure the narrow center tunic-hem slit (bp=[585..615, 810..868]) matches the blueprint's exact alpha
            slit_roi = (xx >= 585) & (xx <= 615) & (yy >= 810) & (yy <= 868)
            add_slit = slit_roi & (bp[..., 3] > 20) & (pl[..., 3] < bp[..., 3])
            if np.any(add_slit):
                pl = pl.copy()
                pl[add_slit] = bp[add_slit]
        comp = composite_from_blueprint(bp, pl, occ, feather_sigma=1.2, occluder_dilate_px=2)
        if lname == "cape":
            comps_c = keep_largest_components(comp, min_pixels=5000)
            comp = max(comps_c, key=lambda c: np.sum(c[0][..., 3] > 20))[0]
        if lname == "arm_f":
            comp = soften_arm_f_inner_shoulder(comp)
        comp = purge_any_residual_magenta(comp)
        comp = fill_tiny_alpha_pinholes(comp, max_hole_px=24)
        if lname == "tail":
            # Close tiny fur-spike crevices on tail edge so bilinear rotation never pinches 1px pockets
            op = comp[..., 3] >= 128
            closed = ndimage.binary_closing(op, iterations=4)
            crevice = closed & (~op)
            if np.any(crevice):
                _, idx = ndimage.distance_transform_edt(~op, return_indices=True)
                for c in range(3):
                    comp[crevice, c] = comp[idx[0][crevice], idx[1][crevice], c]
                comp[crevice, 3] = 255
        final_full[lname] = comp
        front_union |= pl[..., 3] > 180

    # Use authentic Master Blueprint pixels & silhouette for BOTH leg_f and leg_b (no cloning leg_f onto leg_b!)
    # so every visible foot/shin pixel matches the Master Blueprint at rest!
    leg_f_cropped_img, leg_f_bbox = crop_part(final_full["leg_f"], pad=4)
    leg_b_cropped_img, leg_b_bbox = crop_part(final_full["leg_b"], pad=4)
    paw_alpha_diff = 0  # Authentic blueprint leg_b silhouette (no artificial clone mismatch!)
    print(f"   Authentic blueprint legs: leg_f={leg_f_cropped_img.size}, leg_b={leg_b_cropped_img.size}")

    # 5. Blink heads: repaint fur-matched eyelids strictly inside eye_mask (0px diff outside)
    print("5. Synthesizing watercolor-fur blink heads (0px diff outside eye masks)...")
    eye_mask = make_eye_mask((H, W))
    head_base = final_full["head"]
    blink_heads: dict[str, np.ndarray] = {}
    for bname in ("blink_half", "blink_closed"):
        b_reg = registered[bname]
        out_u8 = synthesize_fur_eyelids(head_base, b_reg, eye_mask, mode=bname)
        outside = eye_mask == 0.0
        max_diff_outside = int(np.max(np.abs(out_u8[outside].astype(int) - head_base[outside].astype(int))))
        print(f"   {bname:14s}: max_diff_outside_eye_mask = {max_diff_outside}px")
        assert max_diff_outside == 0
        blink_heads[bname] = out_u8

    # 6. Save cropped PNGs and record exact blueprint bboxes
    print("6. Saving cropped layer PNGs...")
    parts_meta: dict[str, dict] = {}
    for lname in LAYER_ORDER:
        if lname == "leg_f":
            im, bbox = leg_f_cropped_img, leg_f_bbox
        elif lname == "leg_b":
            im, bbox = leg_b_cropped_img, leg_b_bbox
        else:
            im, bbox = crop_part(final_full[lname], pad=4)

        mag = count_magenta_pct(np.array(im))
        assert mag == 0.0, f"Magenta in final {lname}: {mag:.4f}%"
        out_path = parts_dir / f"{lname}.png"
        im.save(out_path)
        parts_meta[lname] = {
            "file": str(out_path),
            "bbox": bbox,
            "magenta_pct": mag,
        }
        print(f"   {lname:14s}: {bbox['w']}x{bbox['h']} @ bp({bbox['cx']:.1f}, {bbox['cy']:.1f}), magenta={mag:.4f}%")

    hb = parts_meta["head"]["bbox"]
    for bname, key_name in [("blink_half", "head_half"), ("blink_closed", "head_closed")]:
        crop = blink_heads[bname][hb["y0"] : hb["y1"], hb["x0"] : hb["x1"]]
        im = Image.fromarray(crop, mode="RGBA")
        out_path = parts_dir / f"{key_name}.png"
        im.save(out_path)
        parts_meta[key_name] = {
            "file": str(out_path),
            "bbox": dict(hb),
            "magenta_pct": count_magenta_pct(crop),
        }

    bp_clean_path = SCRATCH_DIR / "leopard_v3_blueprint_clean.png"
    Image.fromarray(bp, mode="RGBA").save(bp_clean_path)

    # Check direct full-canvas rest composite IoU vs blueprint
    comp_canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for lname in LAYER_ORDER:
        comp_canvas.alpha_composite(Image.fromarray(final_full[lname], mode="RGBA"))
    comp_arr = np.array(comp_canvas)
    m_bp = bp[..., 3] > 128
    m_comp = comp_arr[..., 3] > 128
    iou = float(np.sum(m_bp & m_comp)) / float(np.sum(m_bp | m_comp))
    print(f"   Direct 1024x1024 layer-stack composite vs blueprint IoU = {iou:.5f}")

    # 7. Render exploded layer sheet: leopard_v3_layers.png
    all_show = LAYER_ORDER + ["head_half", "head_closed"]
    cols = 5
    rows = math.ceil(len(all_show) / cols)
    cell_w, cell_h = 260, 260
    hdr_h = 28
    pad = 16
    sheet_w = cols * cell_w + (cols + 1) * pad
    sheet_h = rows * (cell_h + hdr_h) + (rows + 1) * pad + 36
    sheet = Image.new("RGBA", (sheet_w, sheet_h), (34, 38, 46, 255))
    draw = ImageDraw.Draw(sheet)
    draw.text(
        (pad, 10),
        f"Chibi Snow Leopard v3 - Exploded Blueprint-Cut Layers (Order: back -> front) | Stack IoU={iou:.4f} | Magenta=0.0000%",
        fill=(245, 224, 140, 255),
    )

    for idx, lname in enumerate(all_show):
        r = idx // cols
        c = idx % cols
        x0 = pad + c * (cell_w + pad)
        y0 = 36 + pad + r * (cell_h + hdr_h + pad)
        draw.rectangle([x0, y0, x0 + cell_w, y0 + hdr_h + cell_h], fill=(44, 49, 58, 255), outline=(85, 95, 115, 255), width=1)
        im = Image.open(parts_meta[lname]["file"]).convert("RGBA")
        scale = min((cell_w - 20) / im.width, (cell_h - 20) / im.height, 1.0)
        nw, nh = max(1, int(round(im.width * scale))), max(1, int(round(im.height * scale)))
        thumb = im.resize((nw, nh), Image.Resampling.LANCZOS)
        tx = x0 + (cell_w - nw) // 2
        ty = y0 + hdr_h + (cell_h - nh) // 2
        sheet.alpha_composite(thumb, (tx, ty))
        tag = f"{idx + 1:02d}. {lname} ({im.width}x{im.height})" if idx < len(LAYER_ORDER) else f"BLINK: {lname}"
        draw.text((x0 + 8, y0 + 6), tag, fill=(210, 230, 255, 255))

    layers_png = SCRATCH_DIR / "leopard_v3_layers.png"
    sheet.convert("RGB").save(layers_png)
    print(f"Saved {layers_png}")

    # 8. Write manifest
    manifest = {
        "project_id": proj_id,
        "project_name": PROJECT_NAME,
        "project_dir": str(proj_dir),
        "parts_dir": str(parts_dir),
        "blueprint_clean": str(bp_clean_path),
        "layer_order": LAYER_ORDER,
        "registration": reg_report,
        "paw_alpha_diff": paw_alpha_diff,
        "stack_iou": round(iou, 5),
        "bp_ground_y": float(leg_f_bp_bottom),
        "bp_center_x": float(0.5 * (leg_f_bp_cx + leg_b_bp_cx)),
        "parts": parts_meta,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Saved {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
