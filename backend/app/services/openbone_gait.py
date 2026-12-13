from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from app.models import OpenBoneGaitRequest
from app.services.openbone_gait_render import render_travel_verification_strip

__all__ = [
    "GaitBuildResult",
    "GaitReport",
    "LegIkChain",
    "detect_leg_ik_chains",
    "generate_zero_drift_gait",
    "render_travel_verification_strip",
    "upsert_animation_in_doc",
]


@dataclass(frozen=True)
class LegIkChain:
    name: str
    thigh_id: str
    shin_id: str
    foot_id: str | None
    target_id: str
    thigh_len: float
    shin_len: float
    rest_target_x: float
    rest_target_y: float
    rest_foot_rot: float
    hip_offset_x: float
    hip_offset_y: float

    @property
    def total_len(self) -> float:
        return self.thigh_len + self.shin_len


@dataclass(frozen=True)
class GaitReport:
    animation_name: str
    mode: Literal["run", "walk"]
    frames: int
    fps: int
    duration: float
    stride_world_units: float
    stance_fraction: float
    lift_height: float
    torso_lean_deg: float
    leg_length_px: float
    max_reach_ratio: float
    max_foot_drift_px: float
    ik_clamps: int
    planted_runs: dict[str, list[int]]


@dataclass(frozen=True)
class GaitBuildResult:
    animation: dict[str, Any]
    report: GaitReport
    planted_per_frame: list[tuple[bool, bool]]
    ankle_world_xy_per_frame: list[tuple[tuple[float, float], tuple[float, float]]]


def _find_bone_by_id(bones: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(b["id"]): b for b in bones if "id" in b}


def _find_bone_by_name(bones: list[dict[str, Any]], *candidates: str) -> dict[str, Any] | None:
    lower_map = {str(b.get("name", "")).lower(): b for b in bones}
    for cand in candidates:
        if cand.lower() in lower_map:
            return lower_map[cand.lower()]
    for b in bones:
        name = str(b.get("name", "")).lower()
        if any(cand.lower() in name for cand in candidates):
            return b
    return None


def _find_child_bone(
    bones: list[dict[str, Any]], parent_id: str, keyword: str = ""
) -> dict[str, Any] | None:
    children = [b for b in bones if b.get("parent") == parent_id]
    if keyword:
        for child in children:
            if keyword.lower() in str(child.get("name", "")).lower():
                return child
    return children[0] if children else None


def detect_leg_ik_chains(doc: dict[str, Any]) -> tuple[LegIkChain, LegIkChain]:
    skel = doc.get("skeleton") or {}
    bones = list(skel.get("bones") or [])
    iks = list(skel.get("ik") or [])
    by_id = _find_bone_by_id(bones)

    chains: list[LegIkChain] = []
    for ik in iks:
        ik_bones = list(ik.get("bones") or [])
        if len(ik_bones) != 2:
            continue
        thigh = by_id.get(str(ik_bones[0]))
        shin = by_id.get(str(ik_bones[1]))
        target = by_id.get(str(ik.get("target", "")))
        if not thigh or not shin or not target:
            continue
        foot = _find_child_bone(bones, str(shin["id"]), "foot")
        thigh_len = float(thigh.get("length") or 0.0) or math.hypot(
            float(shin.get("x", 0.0)), float(shin.get("y", 0.0))
        )
        shin_len = float(shin.get("length") or 0.0) or (
            math.hypot(float(foot.get("x", 0.0)), float(foot.get("y", 0.0))) if foot else 100.0
        )
        chains.append(
            LegIkChain(
                name=str(ik.get("name", f"ik_{len(chains)}")),
                thigh_id=str(thigh["id"]),
                shin_id=str(shin["id"]),
                foot_id=str(foot["id"]) if foot else None,
                target_id=str(target["id"]),
                thigh_len=max(thigh_len, 1.0),
                shin_len=max(shin_len, 1.0),
                rest_target_x=float(target.get("x", 0.0)),
                rest_target_y=float(target.get("y", 0.0)),
                rest_foot_rot=float(foot.get("rotation", 0.0)) if foot else 0.0,
                hip_offset_x=float(thigh.get("x", 0.0)),
                hip_offset_y=float(thigh.get("y", 0.0)),
            )
        )

    if len(chains) < 2:
        raise ValueError(
            f"Expected at least 2 two-bone leg IK constraints, found {len(chains)}"
        )

    # Order front leg first if named with 'front'/'_f', otherwise keep document order
    def _sort_key(c: LegIkChain) -> tuple[int, str]:
        lower = c.name.lower()
        if "front" in lower or lower.endswith("_f"):
            return (0, lower)
        if "back" in lower or lower.endswith("_b"):
            return (1, lower)
        return (2, lower)

    chains.sort(key=_sort_key)
    return chains[0], chains[1]


def _eval_leg_sample(
    u: float,
    *,
    center_x: float,
    ground_y: float,
    stride: float,
    stance: float,
    lift: float,
    roll_deg: float,
    facing_sign: float,
) -> tuple[float, float, float, bool]:
    """Return (target_x, target_y, foot_roll_delta_deg, planted) at leg phase u in [0, 1)."""
    u = u % 1.0
    half_step = 0.5 * stride * stance
    if u <= stance + 1e-9:
        s = min(max(u / stance, 0.0), 1.0)
        x = center_x + facing_sign * (0.5 - s) * (stride * stance)
        y = ground_y
        if s < 0.15:
            roll = facing_sign * roll_deg * 0.35 * (1.0 - s / 0.15)
        elif s > 0.78:
            roll = -facing_sign * roll_deg * 0.85 * ((s - 0.78) / 0.22)
        else:
            roll = 0.0
        return x, y, roll, True

    w = (u - stance) / max(1.0 - stance, 1e-6)
    ease_x = 0.5 - 0.5 * math.cos(math.pi * w)
    # Slight knee-drive acceleration on the forward swing
    x = center_x + facing_sign * (-half_step + 2.0 * half_step * (ease_x**0.92))
    # Athletic rear kick-up peaking just before mid-swing
    y = ground_y + lift * math.sin(math.pi * (w**0.82))
    if w < 0.55:
        roll = -facing_sign * roll_deg * math.sin(math.pi * (w / 0.55))
    else:
        roll = facing_sign * roll_deg * 0.45 * math.sin(math.pi * ((w - 0.55) / 0.45))
    return x, y, roll, False


def _make_keys(
    times: list[float], values: list[float], *, linear: bool = False
) -> list[dict[str, Any]]:
    keys: list[dict[str, Any]] = []
    for idx, (t, v) in enumerate(zip(times, values, strict=True)):
        curve: Any = "linear" if (linear or idx == len(times) - 1) else [0.42, 0.0, 0.58, 1.0]
        keys.append({"time": round(float(t), 5), "value": round(float(v), 3), "curve": curve})
    return keys


def _timeline(bone_id: str, prop: str, keys: list[dict[str, Any]]) -> dict[str, Any]:
    return {"target": "bone", "id": bone_id, "property": prop, "keys": keys}


def generate_zero_drift_gait(
    doc: dict[str, Any],
    req: OpenBoneGaitRequest,
) -> GaitBuildResult:
    """Build a mathematically grounded, 0.0px-drift IK run or walk animation."""
    skel = doc.get("skeleton") or {}
    bones = list(skel.get("bones") or [])
    leg_f, leg_b = detect_leg_ik_chains(doc)
    leg_len = min(leg_f.total_len, leg_b.total_len)

    hip = _find_bone_by_name(bones, "hip", "hips", "pelvis")
    if hip is None:
        raise ValueError("Could not locate 'hip' bone in .obone skeleton")
    torso = _find_bone_by_name(bones, "torso", "chest", "spine")
    head = _find_bone_by_name(bones, "head")
    arm_f_u = _find_bone_by_name(bones, "arm_f_upper", "upper_arm_f")
    arm_f_l = _find_bone_by_name(bones, "arm_f_lower", "lower_arm_f")
    arm_b_u = _find_bone_by_name(bones, "arm_b_upper", "upper_arm_b")
    arm_b_l = _find_bone_by_name(bones, "arm_b_lower", "lower_arm_b")
    sword = _find_bone_by_name(bones, "sword", "weapon")
    cape_1 = _find_bone_by_name(bones, "cape_1", "cape", "cloak")

    is_run = req.mode == "run"
    frames = req.frames or (16 if is_run else 12)
    fps = req.fps or (16 if is_run else 12)
    duration = req.duration or (frames / float(fps))
    stance = req.stance_fraction if req.stance_fraction is not None else (0.44 if is_run else 0.625)
    lift = (
        req.lift_height if req.lift_height is not None else (leg_len * (0.40 if is_run else 0.16))
    )
    torso_lean = req.torso_lean_deg if req.torso_lean_deg is not None else (18.0 if is_run else 7.0)
    facing_sign = 1.0 if req.facing == "right" else -1.0
    anim_name = req.animation_name or req.mode

    rest_hip_y = float(hip.get("y", leg_len))
    ground_y = min(leg_f.rest_target_y, leg_b.rest_target_y)
    center_x = 0.5 * (leg_f.rest_target_x + leg_b.rest_target_x)

    # Athletic hip bounce: drop noticeably at wide stance so legs reach wide without clamping,
    # then spring sharply upward at push-off/flight!
    stance_drop = leg_len * (0.21 if is_run else 0.10)
    flight_lift = leg_len * (0.04 if is_run else 0.02)
    hip_low_y = max(ground_y + leg_len * 0.62, rest_hip_y - stance_drop)
    hip_high_y = min(ground_y + leg_len * 0.96, rest_hip_y - leg_len * 0.05 + flight_lift)

    desired_stride = (
        req.stride_world_units
        if req.stride_world_units is not None
        else leg_len * (1.85 if is_run else 0.95)
    )

    # Exact multi-frame reachability solver: guarantee max(dist / L) <= 0.985 on EVERY frame!
    sample_ts = [i / float(frames) for i in range(frames)]
    key_times = [t * duration for t in sample_ts] + [duration]

    def _hip_xy(t: float) -> tuple[float, float]:
        bounce = 0.5 - 0.5 * math.cos(4.0 * math.pi * (t - 0.06))
        hy = hip_low_y + bounce * (hip_high_y - hip_low_y)
        hx = float(hip.get("x", 0.0)) + facing_sign * (8.0 if is_run else 3.0) * math.sin(
            4.0 * math.pi * t
        )
        return hx, hy

    def _peak_reach_ratio(candidate_stride: float) -> float:
        peak = 0.0
        for t in sample_ts:
            hx, hy = _hip_xy(t)
            for phase_off, chain in ((0.0, leg_f), (0.5, leg_b)):
                lx, ly, _, _ = _eval_leg_sample(
                    t + phase_off,
                    center_x=center_x,
                    ground_y=ground_y,
                    stride=candidate_stride,
                    stance=stance,
                    lift=lift,
                    roll_deg=req.roll_deg,
                    facing_sign=facing_sign,
                )
                peak = max(peak, math.hypot(lx - hx, hy - ly) / chain.total_len)
        return peak

    safe_stride = desired_stride
    if _peak_reach_ratio(safe_stride) > 0.984:
        lo, hi = 20.0, desired_stride
        for _ in range(18):
            mid = 0.5 * (lo + hi)
            if _peak_reach_ratio(mid) <= 0.984:
                lo = mid
            else:
                hi = mid
        safe_stride = lo

    hip_ys: list[float] = []
    hip_xs: list[float] = []
    f_xs: list[float] = []
    f_ys: list[float] = []
    f_rots: list[float] = []
    b_xs: list[float] = []
    b_ys: list[float] = []
    b_rots: list[float] = []
    planted_per_frame: list[tuple[bool, bool]] = []
    ankle_xy_per_frame: list[tuple[tuple[float, float], tuple[float, float]]] = []

    max_reach_ratio = 0.0
    ik_clamps = 0
    planted_runs: dict[str, list[int]] = {leg_f.name: [], leg_b.name: []}
    planted_world_xs: dict[str, list[float]] = {leg_f.name: [], leg_b.name: []}

    for idx, t in enumerate(sample_ts + [0.0]):
        hx, hy = _hip_xy(t)
        hip_ys.append(hy)
        hip_xs.append(hx)

        fx, fy, froll, f_planted = _eval_leg_sample(
            t,
            center_x=center_x,
            ground_y=ground_y,
            stride=safe_stride,
            stance=stance,
            lift=lift,
            roll_deg=req.roll_deg,
            facing_sign=facing_sign,
        )
        bx, by, broll, b_planted = _eval_leg_sample(
            t + 0.5,
            center_x=center_x,
            ground_y=ground_y,
            stride=safe_stride,
            stance=stance,
            lift=lift,
            roll_deg=req.roll_deg,
            facing_sign=facing_sign,
        )

        # Verify reachability for both legs
        for lx, ly, lchain in ((fx, fy, leg_f), (bx, by, leg_b)):
            dist = math.hypot(lx - hx, hy - ly)
            ratio = dist / lchain.total_len
            max_reach_ratio = max(max_reach_ratio, ratio)
            if ratio >= 0.995:
                ik_clamps += 1

        f_xs.append(fx)
        f_ys.append(fy)
        f_rots.append(leg_f.rest_foot_rot + froll)
        b_xs.append(bx)
        b_ys.append(by)
        b_rots.append(leg_b.rest_foot_rot + broll)

        if idx < frames:
            planted_per_frame.append((f_planted, b_planted))
            ankle_xy_per_frame.append(((fx, fy), (bx, by)))
            if f_planted:
                planted_runs[leg_f.name].append(idx)
                planted_world_xs[leg_f.name].append(fx + facing_sign * safe_stride * t)
            if b_planted:
                planted_runs[leg_b.name].append(idx)
                # Wrap continuous cycle world X for leg_b around phase 0.5
                t_b = t if t >= 0.5 else t + 1.0
                planted_world_xs[leg_b.name].append(bx + facing_sign * safe_stride * t_b)

    # Compute max planted-foot world drift across consecutive planted frames
    max_drift = 0.0
    for world_xs in planted_world_xs.values():
        if len(world_xs) >= 2:
            drift = max(world_xs) - min(world_xs)
            max_drift = max(max_drift, drift)

    timelines: list[dict[str, Any]] = [
        _timeline(str(hip["id"]), "y", _make_keys(key_times, hip_ys)),
        _timeline(str(hip["id"]), "x", _make_keys(key_times, hip_xs)),
        # Linear interpolation on IK foot X/Y guarantees exact constant-velocity stance!
        _timeline(leg_f.target_id, "x", _make_keys(key_times, f_xs, linear=True)),
        _timeline(leg_f.target_id, "y", _make_keys(key_times, f_ys, linear=True)),
        _timeline(leg_b.target_id, "x", _make_keys(key_times, b_xs, linear=True)),
        _timeline(leg_b.target_id, "y", _make_keys(key_times, b_ys, linear=True)),
    ]
    if leg_f.foot_id:
        timelines.append(_timeline(leg_f.foot_id, "rotation", _make_keys(key_times, f_rots)))
    if leg_b.foot_id:
        timelines.append(_timeline(leg_b.foot_id, "rotation", _make_keys(key_times, b_rots)))

    # Dynamic upper body, counter-swing arms, sword follow-through & cape flutter
    cycle_ts = sample_ts + [0.0]

    def _add_rot(
        bone: dict[str, Any] | None,
        default_base: float,
        bias: float,
        amp: float,
        freq: float,
        phase: float,
        use_cos: bool = False,
    ) -> None:
        if bone is None:
            return
        base = float(bone.get("rotation", default_base))
        fn = math.cos if use_cos else math.sin
        vals = [
            base + facing_sign * (bias + amp * fn(freq * math.pi * t + phase))
            for t in cycle_ts
        ]
        timelines.append(_timeline(str(bone["id"]), "rotation", _make_keys(key_times, vals)))

    _add_rot(torso, 0.0, -torso_lean, -(3.8 if is_run else 1.5), 4.0, 0.0, use_cos=True)
    _add_rot(head, 0.0, torso_lean * 0.72, 2.4 if is_run else 1.0, 4.0, -0.5, use_cos=True)
    arm_amp = 46.0 if is_run else 24.0
    _add_rot(arm_f_u, 172.0, -(18.0 if is_run else 0.0), -arm_amp * 0.85, 2.0, 0.0, use_cos=True)
    _add_rot(arm_f_l, 12.0, 38.0 if is_run else 20.0, 20.0 if is_run else 10.0, 2.0, -0.6)
    _add_rot(sword, -26.0, -(40.0 if is_run else 10.0), -(14.0 if is_run else 6.0), 2.0, -1.1)
    _add_rot(arm_b_u, -166.0, 8.0 if is_run else 0.0, arm_amp, 2.0, 0.0, use_cos=True)
    _add_rot(arm_b_l, 4.0, 54.0 if is_run else 22.0, -(26.0 if is_run else 10.0), 2.0, -0.4)
    _add_rot(cape_1, 138.0, -(18.0 if is_run else 6.0), -(9.0 if is_run else 3.0), 4.0, -0.8)

    existing_id = None
    for anim in doc.get("animations") or []:
        if anim.get("name") == anim_name:
            existing_id = anim.get("id")
            break
    anim_id = str(existing_id or f"anim_{uuid.uuid4().hex[:7]}")

    animation_obj = {
        "id": anim_id,
        "name": anim_name,
        "duration": round(duration, 4),
        "timelines": timelines,
        "events": [
            {"time": 0.0, "name": "step_f"},
            {"time": round(duration * 0.5, 4), "name": "step_b"},
        ],
    }

    report = GaitReport(
        animation_name=anim_name,
        mode=req.mode,
        frames=frames,
        fps=fps,
        duration=round(duration, 4),
        stride_world_units=round(safe_stride, 2),
        stance_fraction=round(stance, 3),
        lift_height=round(lift, 2),
        torso_lean_deg=round(torso_lean, 2),
        leg_length_px=round(leg_len, 2),
        max_reach_ratio=round(max_reach_ratio, 4),
        max_foot_drift_px=round(max_drift, 4),
        ik_clamps=ik_clamps,
        planted_runs=planted_runs,
    )
    return GaitBuildResult(
        animation=animation_obj,
        report=report,
        planted_per_frame=planted_per_frame,
        ankle_world_xy_per_frame=ankle_xy_per_frame,
    )


def upsert_animation_in_doc(doc: dict[str, Any], animation: dict[str, Any]) -> None:
    anims = list(doc.get("animations") or [])
    replaced = False
    for idx, item in enumerate(anims):
        if item.get("name") == animation["name"]:
            anims[idx] = animation
            replaced = True
            break
    if not replaced:
        anims.append(animation)
    doc["animations"] = anims
