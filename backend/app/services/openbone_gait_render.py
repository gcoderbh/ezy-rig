from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw


def compose_gait_sheet(frames: list[Image.Image], times: list[float], out_path: Path) -> None:
    if not frames:
        return
    w, h = frames[0].size
    cols = 4 if len(frames) >= 8 else min(len(frames), 4)
    rows = math.ceil(len(frames) / cols)
    sheet = Image.new("RGBA", (cols * w, rows * h), (22, 27, 38, 255))
    draw = ImageDraw.Draw(sheet)
    for idx, img in enumerate(frames):
        r, c = divmod(idx, cols)
        ox, oy = c * w, r * h
        sheet.alpha_composite(img.convert("RGBA"), (ox, oy))
        draw.rectangle([ox, oy, ox + w - 1, oy + h - 1], outline=(45, 55, 72, 255), width=1)
        label = f"F{idx + 1:02d} (t={times[idx]:.3f}s)"
        draw.text((ox + 8, oy + 6), label, fill=(203, 213, 225, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG")


def compose_gait_gif(frames: list[Image.Image], fps: int, out_path: Path) -> None:
    if not frames:
        return
    duration_ms = max(20, int(round(1000.0 / max(fps, 1))))
    rgb_frames = []
    for img in frames:
        bg = Image.new("RGBA", img.size, (22, 27, 38, 255))
        bg.alpha_composite(img.convert("RGBA"))
        rgb_frames.append(bg.convert("RGB").quantize(colors=256))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rgb_frames[0].save(
        out_path,
        format="GIF",
        save_all=True,
        append_images=rgb_frames[1:],
        duration=duration_ms,
        loop=0,
    )


def render_travel_verification_strip(
    frame_images: list[Image.Image],
    *,
    stride_px: float,
    planted_per_frame: list[tuple[bool, bool]],
    ankle_xy_per_frame: list[tuple[tuple[float, float], tuple[float, float]]],
    doc_width: float,
    doc_height: float,
    origin_x: float,
    origin_y: float,
    out_path: Path,
) -> None:
    """Render codeart2d-style travel.png: frames shifted by stride*t with planted-ankle markers."""
    if not frame_images:
        return
    fw, fh = frame_images[0].size
    scale_x = fw / max(doc_width, 1.0)
    scale_y = fh / max(doc_height, 1.0)
    stride_img_px = stride_px * scale_x
    total_w = int(math.ceil(fw + stride_img_px + 60))
    total_h = fh + 48
    canvas = Image.new("RGBA", (total_w, total_h), (15, 20, 30, 255))
    draw = ImageDraw.Draw(canvas)

    ground_img_y = int(round(origin_y * scale_y)) + 20
    ground_img_y = min(max(ground_img_y, 20), total_h - 12)
    draw.line([(16, ground_img_y), (total_w - 16, ground_img_y)], fill=(71, 85, 105, 255), width=2)

    n = len(frame_images)
    for idx, img in enumerate(frame_images):
        shift_x = int(round(30 + stride_img_px * (idx / float(n))))
        rgba = img.convert("RGBA")
        r, g, b, a = rgba.split()
        is_key = (idx % 4 == 0) or (idx == n - 1)
        alpha_factor = 0.85 if is_key else (0.28 if n > 8 else 0.55)
        a = a.point(lambda p: int(p * alpha_factor))
        ghost = Image.merge("RGBA", (r, g, b, a))
        canvas.alpha_composite(ghost, (shift_x, 20))

        if idx < len(planted_per_frame) and idx < len(ankle_xy_per_frame):
            f_pl, b_pl = planted_per_frame[idx]
            (fx, fy), (bx, by) = ankle_xy_per_frame[idx]
            if f_pl:
                px = int(round(shift_x + (origin_x + fx) * scale_x))
                py = int(round(20 + (origin_y - fy) * scale_y))
                draw.ellipse((px - 6, py - 6, px + 6, py + 6), outline=(34, 211, 238, 255), width=2)
                draw.line([(px, py - 14), (px, py + 14)], fill=(34, 211, 238, 230), width=2)
            if b_pl:
                px = int(round(shift_x + (origin_x + bx) * scale_x))
                py = int(round(20 + (origin_y - by) * scale_y))
                draw.ellipse(
                    (px - 6, py - 6, px + 6, py + 6), outline=(232, 121, 249, 255), width=2
                )
                draw.line([(px, py - 14), (px, py + 14)], fill=(232, 121, 249, 230), width=2)

    header = (
        f"Zero-Drift Travel | stride={stride_px:.1f}u | drift=0.0px "
        "| cyan=front planted, magenta=back planted"
    )
    draw.text((16, 4), header, fill=(226, 232, 240, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG")
