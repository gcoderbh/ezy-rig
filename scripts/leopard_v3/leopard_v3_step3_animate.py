from __future__ import annotations

import asyncio
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services.openbone_mcp import OpenBoneMcpClient, extract_text_payload

SCRATCH_DIR = Path(
    os.environ.get("LEOPARD_V3_WORK_DIR", REPO_ROOT / "workspace_data" / "leopard_v3_work")
).resolve()
MANIFEST = json.loads((SCRATCH_DIR / "leopard_v3_manifest.json").read_text(encoding="utf-8"))
RIG = MANIFEST["rig"]
OBONE_PATH = Path(RIG["obone_path"])

FPS = 24
STRIDE_FRAMES = 16
RUN_FRAMES = 32
IDLE_FRAMES = 36
BLINK_FRAMES = 6

L1 = float(RIG["l1"])  # 50.0
L2 = float(RIG["l2"])  # 48.0
GROUND_ANKLE_Y = 18.0
PELVIS_CENTER_X = 0.0
REST_PELVIS_Y = float(RIG["pelvis_w"][1])  # 101.0
HIP_F_OFF = (RIG["hip_f_w"][0] - RIG["pelvis_w"][0], RIG["hip_f_w"][1] - RIG["pelvis_w"][1])
HIP_B_OFF = (RIG["hip_b_w"][0] - RIG["pelvis_w"][0], RIG["hip_b_w"][1] - RIG["pelvis_w"][1])


async def call_ok(client: OpenBoneMcpClient, tool: str, args: dict):
    res = await client.call_tool(tool, args)
    if res.get("isError"):
        raise RuntimeError(f"Tool {tool} failed: {extract_text_payload(res)}")
    return extract_text_payload(res), res


def norm_deg(a: float) -> float:
    return ((a + 180.0) % 360.0) - 180.0


def solve_2bone_ik_angles(
    hx: float, hy: float, tx: float, ty: float, l1: float = L1, l2: float = L2
) -> tuple[float, float]:
    """Analytical 2-bone IK (bendPositive=False, knee bends forward +X). Returns (thigh_world_deg, shin_world_deg)."""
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


def make_keys(times: list[float], values: list[float], *, linear: bool = False) -> list[dict[str, Any]]:
    keys: list[dict[str, Any]] = []
    for idx, (t, v) in enumerate(zip(times, values, strict=True)):
        curve: Any = "linear" if (linear or idx == len(times) - 1) else [0.42, 0.0, 0.58, 1.0]
        keys.append({"time": round(float(t), 4), "value": round(float(v), 3), "curve": curve})
    return keys


def eval_run_leg(
    u: float,
    *,
    center_x: float = PELVIS_CENTER_X,
    ground_y: float = GROUND_ANKLE_Y,
    stride: float = 220.0,
    stance: float = 0.38,
    lift: float = 28.0,
    kick_over: float = 16.0,
    reach_over: float = 16.0,
) -> tuple[float, float, float, float, float, bool]:
    """Chibi 3/4 run stride matching the v2 Zero-Drift Gait IK baseline:
    compact readable forward/up step + 3/4 foreshortening (shorter & slightly larger toward camera),
    no near-horizontal pendulum swing, 0.0px stance drift.
    Returns (target_x, target_y, desired_foot_world_rot_deg, foot_scale_x, foot_scale_y, planted)."""
    u = u % 1.0
    half_stance = 0.5 * stride * stance  # 41.8u -> clean chibi stride matching old-run proportions
    if u < stance - 1e-6:
        s = min(max(u / stance, 0.0), 1.0)
        x = center_x + half_stance * (1.0 - 2.0 * s)
        y = ground_y
        # Keep paw sole flat & unscaled on ground during stance -> 0.0 deg world rot, drift=0.0px!
        return x, y, 0.0, 1.0, 1.0, True

    # Swing phase (u in [stance, 1.0)): compact back-kick -> crisp passing tuck -> forward/up step
    w = min(max((u - stance) / (1.0 - stance), 0.0), 1.0)
    x_lin = -half_stance + (2.0 * half_stance) * (0.5 - 0.5 * math.cos(math.pi * w))
    x_over = -kick_over * math.sin(math.pi * w) * math.exp(-((w - 0.16) / 0.24) ** 2) + reach_over * math.sin(
        math.pi * w
    ) * math.exp(-((w - 0.84) / 0.24) ** 2)
    x = center_x + x_lin + x_over
    y = ground_y + lift * (math.sin(math.pi * w) ** 0.92)
    # Gentle chibi paw roll while airborne: subtle back-kick (-15 deg) and forward lift (+12 deg)
    foot_rot = -15.0 * math.sin(math.pi * w) * math.exp(-((w - 0.22) / 0.28) ** 2) + 12.0 * math.sin(
        math.pi * w
    ) * math.exp(-((w - 0.82) / 0.26) ** 2)
    # 3/4 perspective foreshortening: as the leg steps forward toward camera, slightly wider/larger & shorter
    env = math.sin(math.pi * w)
    fwd = max(-1.0, min(1.0, (x - center_x) / 50.0))
    scale_x = 1.0 + 0.055 * env * max(fwd, 0.0) - 0.030 * env * max(-fwd, 0.0)
    scale_y = 1.0 - 0.095 * env * max(fwd, 0.0) - 0.020 * env * (1.0 - abs(fwd))
    return x, y, foot_rot, scale_x, scale_y, False


async def main() -> None:
    doc = json.loads(OBONE_PATH.read_text(encoding="utf-8"))
    bones_by_name = {b["name"]: b for b in doc["skeleton"]["bones"]}
    slots_by_name = {s["name"]: s for s in doc["skeleton"]["slots"]}
    head_slot_id = slots_by_name["head"]["id"]

    # Base setup transforms for additive offsets
    def b_base(name: str) -> tuple[float, float, float]:
        b = bones_by_name[name]
        return float(b.get("x", 0.0)), float(b.get("y", 0.0)), float(b.get("rotation", 0.0))

    PELVIS_X0, PELVIS_Y0, PELVIS_R0 = b_base("pelvis")
    CHEST_X0, CHEST_Y0, CHEST_R0 = b_base("chest")
    NECK_X0, NECK_Y0, NECK_R0 = b_base("neck")
    HEAD_X0, HEAD_Y0, HEAD_R0 = b_base("head")
    TWIST_X0, TWIST_Y0, TWIST_R0 = b_base("twist")
    SKIRT_F_X0, SKIRT_F_Y0, SKIRT_F_R0 = b_base("skirt_f")
    SKIRT_B_X0, SKIRT_B_Y0, SKIRT_B_R0 = b_base("skirt_b")
    SF_X0, SF_Y0, SF_R0 = b_base("shoulder_f")
    SB_X0, SB_Y0, SB_R0 = b_base("shoulder_b")
    AFU_R0 = b_base("arm_f_upper")[2]
    AFL_R0 = b_base("arm_f_lower")[2]
    ABU_R0 = b_base("arm_b_upper")[2]
    ABL_R0 = b_base("arm_b_lower")[2]
    EF1_R0 = b_base("ear_f_1")[2]
    EF2_R0 = b_base("ear_f_2")[2]
    EB1_R0 = b_base("ear_b_1")[2]
    EB2_R0 = b_base("ear_b_2")[2]
    T1_R0 = b_base("tail_1")[2]
    T2_R0 = b_base("tail_2")[2]
    T3_R0 = b_base("tail_3")[2]
    C1_R0 = b_base("cape_1")[2]
    C2_R0 = b_base("cape_2")[2]
    C3_R0 = b_base("cape_3")[2]

    # Pre-compute rest thigh angles for skirt-follow delta calculation
    rest_th_f, _ = solve_2bone_ik_angles(RIG["hip_f_w"][0], RIG["hip_f_w"][1], RIG["ik_f_w"][0], RIG["ik_f_w"][1], L1, L2)
    rest_th_b, _ = solve_2bone_ik_angles(RIG["hip_b_w"][0], RIG["hip_b_w"][1], RIG["ik_b_w"][0], RIG["ik_b_w"][1], L1, L2)

    async with OpenBoneMcpClient(timeout=120.0) as client:
        await call_ok(client, "open_project", {"path": str(OBONE_PATH.resolve())})

        # Clean any existing animations/state machines if re-running
        cur_doc = json.loads(OBONE_PATH.read_text(encoding="utf-8"))
        for sm in list(cur_doc.get("stateMachines", [])):
            await call_ok(client, "delete_state_machine", {"stateMachine": sm["id"]})
        for an in list(cur_doc.get("animations", [])):
            await call_ok(client, "delete_animation", {"animation": an["id"]})

        # =====================================================================
        # 1. RUN ANIMATION (32 frames = 2 strides of 16 + blink @ 24 FPS)
        # =====================================================================
        run_dur = round(RUN_FRAMES / float(FPS), 4)
        await call_ok(client, "create_animation", {"name": "run", "duration": run_dur})
        run_times = [round(i / float(FPS), 4) for i in range(RUN_FRAMES + 1)]

        # First pass: compute pelvis + leg IK across 16-frame stride (plus periodic wrap for lagged follow-through!)
        stride_pelvis_x: list[float] = []
        stride_pelvis_y: list[float] = []
        stride_pelvis_rot: list[float] = []
        stride_fx: list[float] = []
        stride_fy: list[float] = []
        stride_bx: list[float] = []
        stride_by: list[float] = []
        stride_f_foot_rot: list[float] = []
        stride_b_foot_rot: list[float] = []
        stride_f_sx: list[float] = []
        stride_f_sy: list[float] = []
        stride_b_sx: list[float] = []
        stride_b_sy: list[float] = []
        stride_th_f_deg: list[float] = []
        stride_th_b_deg: list[float] = []

        for k in range(STRIDE_FRAMES):
            u = k / float(STRIDE_FRAMES)
            # Pelvis bobs twice per stride: lowest at mid-stance (u~0.16, 0.66), highest at flight (u~0.43, 0.93)
            bob = 0.5 - 0.5 * math.cos(4.0 * math.pi * (u - 0.16))
            py = 96.5 + 13.5 * bob  # 96.5u .. 110.0u -> bouncy chibi bob matching old-run proportions!
            px = 3.0 * math.sin(4.0 * math.pi * u)
            # Pelvis rotates +-5.5 deg in sync with the legs
            prot = PELVIS_R0 + 5.5 * math.sin(2.0 * math.pi * u)

            stride_pelvis_x.append(px)
            stride_pelvis_y.append(py)
            stride_pelvis_rot.append(prot)

            # Rotate hip offsets with pelvis rotation delta
            d_rad = math.radians(prot - PELVIS_R0)
            c_d, s_d = math.cos(d_rad), math.sin(d_rad)
            hf_wx = px + HIP_F_OFF[0] * c_d - HIP_F_OFF[1] * s_d
            hf_wy = py + HIP_F_OFF[0] * s_d + HIP_F_OFF[1] * c_d
            hb_wx = px + HIP_B_OFF[0] * c_d - HIP_B_OFF[1] * s_d
            hb_wy = py + HIP_B_OFF[0] * s_d + HIP_B_OFF[1] * c_d

            fx, fy, f_des_rot, f_sx, f_sy, _ = eval_run_leg(u)
            bx, by, b_des_rot, b_sx, b_sy, _ = eval_run_leg((u + 0.5) % 1.0)
            th_f, shn_f = solve_2bone_ik_angles(hf_wx, hf_wy, fx, fy, L1, L2)
            th_b, shn_b = solve_2bone_ik_angles(hb_wx, hb_wy, bx, by, L1, L2)

            stride_fx.append(fx)
            stride_fy.append(fy)
            stride_bx.append(bx)
            stride_by.append(by)
            stride_f_foot_rot.append(norm_deg(f_des_rot - shn_f))
            stride_b_foot_rot.append(norm_deg(b_des_rot - shn_b))
            stride_f_sx.append(f_sx)
            stride_f_sy.append(f_sy)
            stride_b_sx.append(b_sx)
            stride_b_sy.append(b_sy)
            stride_th_f_deg.append(th_f)
            stride_th_b_deg.append(th_b)

        def sample_periodic(arr: list[float], idx_f: float) -> float:
            n = len(arr)
            f = idx_f % n
            i0 = int(math.floor(f)) % n
            i1 = (i0 + 1) % n
            frac = f - math.floor(f)
            return arr[i0] * (1.0 - frac) + arr[i1] * frac

        # Pre-compute zero-mean lagged leg-drive signals for per-panel tunic hem (1.2-frame cloth lag)
        # skirt_b (viewer-left hem) sits over leg_f; skirt_f (viewer-right hem) sits over leg_b.
        max_leg_x = max(max(abs(v) for v in stride_fx), max(abs(v) for v in stride_bx), 1.0)
        raw_nf = [sample_periodic(stride_fx, k - 1.2) / max_leg_x for k in range(STRIDE_FRAMES)]
        raw_nb = [sample_periodic(stride_bx, k - 1.2) / max_leg_x for k in range(STRIDE_FRAMES)]
        mean_nf = sum(raw_nf) / len(raw_nf)
        mean_nb = sum(raw_nb) / len(raw_nb)
        drive_nf = [v - mean_nf for v in raw_nf]
        drive_nb = [v - mean_nb for v in raw_nb]

        # Build 33 keyframe values (F00..F32, seamless 2-stride loop)
        pelvis_xs, pelvis_ys, pelvis_rots = [], [], []
        chest_rots = []
        neck_ys, head_rots, head_xs = [], [], []
        twist_ys = []
        skirt_f_xs, skirt_f_ys, skirt_f_sxs, skirt_f_rots = [], [], [], []
        skirt_b_xs, skirt_b_ys, skirt_b_sxs, skirt_b_rots = [], [], [], []
        sf_xs, sf_ys, sb_xs, sb_ys = [], [], [], []
        afu_rots, afl_rots, abu_rots, abl_rots = [], [], [], []
        ef1_rots, ef2_rots, eb1_rots, eb2_rots = [], [], [], []
        t1_rots, t2_rots, t3_rots = [], [], []
        c1_rots, c2_rots, c3_rots = [], [], []
        fx_list, fy_list, bx_list, by_list, frot_list, brot_list = [], [], [], [], [], []
        fsx_list, fsy_list, bsx_list, bsy_list = [], [], [], []

        for i in range(RUN_FRAMES + 1):
            k = i % STRIDE_FRAMES
            u = k / float(STRIDE_FRAMES)

            pelvis_xs.append(stride_pelvis_x[k])
            pelvis_ys.append(stride_pelvis_y[k])
            pelvis_rots.append(stride_pelvis_rot[k])

            fx_list.append(stride_fx[k])
            fy_list.append(stride_fy[k])
            bx_list.append(stride_bx[k])
            by_list.append(stride_by[k])
            frot_list.append(stride_f_foot_rot[k])
            brot_list.append(stride_b_foot_rot[k])
            fsx_list.append(stride_f_sx[k])
            fsy_list.append(stride_f_sy[k])
            bsx_list.append(stride_b_sx[k])
            bsy_list.append(stride_b_sy[k])

            # Forward lean 12 deg (-12 deg CW in chest, counter-oscillating slightly with stride)
            lean_deg = -12.0 - 1.5 * math.cos(4.0 * math.pi * (u - 0.35))
            # Chest counter-rotates slightly against pelvis rotation
            chest_r = CHEST_R0 + lean_deg - (stride_pelvis_rot[k] - PELVIS_R0) * 0.45
            chest_rots.append(chest_r)

            # Head stays level (counter-rotates forward lean) and lags pelvis bob by 1.5 frames!
            pelvis_world_rot = stride_pelvis_rot[k]
            chest_world_rot = pelvis_world_rot + chest_r
            # Lagged bob (1.5 frames behind pelvis)
            lag_bob = (sample_periodic(stride_pelvis_y, k - 1.5) - 103.25) / 6.75
            head_r = HEAD_R0 + (90.0 - chest_world_rot) - 2.0 + 3.0 * lag_bob
            head_rots.append(head_r)
            # Subtle head bob lag along neck/head local X (vertical)
            head_xs.append(HEAD_X0 - 2.5 * lag_bob)

            # TUNIC HEM (3/4 perspective, rest=hanging, zero-mean over cycle, driven per-leg):
            # When the leg under a panel steps forward (+), the thigh pushes that panel slightly forward
            # (pelvis local -y) and slightly up (+x) with 3/4 vertical foreshortening (scaleX < 1) and tiny tilt.
            # When the leg trails (-), that panel drops and trails symmetrically. At passing frames, it hangs at rest!
            nf = drive_nf[k]  # drives skirt_b (viewer-left panel over leg_f)
            nb = drive_nb[k]  # drives skirt_f (viewer-right panel over leg_b)
            skirt_f_xs.append(SKIRT_F_X0 + 2.2 * nb)
            skirt_f_ys.append(SKIRT_F_Y0 - 4.8 * nb)
            skirt_f_sxs.append(1.0 - 0.09 * nb)
            skirt_f_rots.append(SKIRT_F_R0 + 6.5 * nb)

            skirt_b_xs.append(SKIRT_B_X0 + 2.0 * nf)
            skirt_b_ys.append(SKIRT_B_Y0 - 4.4 * nf)
            skirt_b_sxs.append(1.0 - 0.08 * nf)
            skirt_b_rots.append(SKIRT_B_R0 + 6.0 * nf)

            # REAL CHEST TWIST (counter to pelvis):
            # When near leg (leg_f) is forward (u ~ 0.0 -> cos > 0), near shoulder goes BACK (-X)
            # and interior features (buckle & strap) slide toward the RIGHT edge (+X = chest local -Y)!
            # Then at u ~ 0.5 (far leg forward), near shoulder comes FORWARD (+X) and buckle slides LEFT (-X = chest local +Y)!
            contra = math.cos(2.0 * math.pi * (u + 0.03))
            # twist local Y: -Y is world +X! Amplitude +-7.4u -> ~11-12px interior slide, <=2px silhouette!
            twist_ys.append(TWIST_Y0 - 7.4 * contra)
            # Subtle neck parallax in sync with chest twist
            neck_ys.append(NECK_Y0 - 2.2 * contra)

            # Shoulders stay snugly seated in the armhole & 100% tucked under collar_front!
            # Remember chest local -Y is world +X (toward armhole center), local +Y is world -X
            sf_xs.append(SF_X0 - 0.8 * contra)
            sf_ys.append(SF_Y0 - 4.0 + 2.2 * contra)   # tucked 4u deeper into armhole so dark armhole oval never shows!
            sb_xs.append(SB_X0 + 0.8 * contra)
            sb_ys.append(SB_Y0 + 6.5 - 2.0 * contra)   # tucked 6.5u deeper into chest on far side -> zero armpit seam gap!

            # Arms swing naturally opposite to legs with soft elbow bend (-6 deg to +20 deg)
            # Keep natural forward-running arm carriage (+20 deg forward bias so arm never T-poses backward!)
            afu_rots.append(AFU_R0 + 22.0 - 24.0 * contra)
            afl_rots.append(AFL_R0 + 7.0 - 13.0 * contra)  # -6 deg (back) to +20 deg (forward)!
            abu_rots.append(ABU_R0 - 12.0 + 24.0 * contra)
            abl_rots.append(ABL_R0 + 7.0 + 13.0 * contra)  # -6 deg to +20 deg!

            # Floppy 2-bone ears: 2.5-frame lag behind head bob, 20% overshoot, tips bend with extra lag,
            # ear_b slightly out of phase (0.8 frames behind ear_f)!
            e_phase_f = 4.0 * math.pi * (u - 2.5 / STRIDE_FRAMES)
            e_phase_f2 = 4.0 * math.pi * (u - 3.5 / STRIDE_FRAMES)
            e_phase_b = 4.0 * math.pi * (u - 3.3 / STRIDE_FRAMES)
            e_phase_b2 = 4.0 * math.pi * (u - 4.3 / STRIDE_FRAMES)
            # Base bounce + 20% second-harmonic overshoot
            ef1_rots.append(EF1_R0 + 10.0 + 15.0 * math.sin(e_phase_f) + 3.0 * math.sin(2.0 * e_phase_f))
            ef2_rots.append(EF2_R0 + 6.0 + 18.0 * math.sin(e_phase_f2))
            eb1_rots.append(EB1_R0 + 11.0 + 14.0 * math.sin(e_phase_b) + 2.8 * math.sin(2.0 * e_phase_b))
            eb2_rots.append(EB2_R0 + 6.0 + 16.0 * math.sin(e_phase_b2))

            # Tail: lively travelling S-wave across 3 segments (tip >= 30px peak-to-peak, cleanly clear of cape!)
            t1_rots.append(T1_R0 + 4.0 + 10.0 * math.sin(4.0 * math.pi * (u - 0.14)))
            t2_rots.append(T2_R0 + 14.0 + 15.0 * math.sin(4.0 * math.pi * (u - 0.30)))
            t3_rots.append(T3_R0 + 10.0 + 18.0 * math.sin(4.0 * math.pi * (u - 0.46)))

            # Cape: billowing back behind runner with travelling wave so restored lower-left corner swings plausibly!
            c1_rots.append(C1_R0 - 15.0 - 11.0 * math.sin(4.0 * math.pi * (u - 0.16)))
            c2_rots.append(C2_R0 - 6.0 + 14.0 * math.sin(4.0 * math.pi * (u - 0.32)))
            c3_rots.append(C3_R0 - 4.0 + 16.0 * math.sin(4.0 * math.pi * (u - 0.48)))

        run_timelines = [
            ("pelvis", "x", pelvis_xs, False),
            ("pelvis", "y", pelvis_ys, False),
            ("pelvis", "rotation", pelvis_rots, False),
            ("chest", "rotation", chest_rots, False),
            ("neck", "y", neck_ys, False),
            ("head", "rotation", head_rots, False),
            ("head", "x", head_xs, False),
            ("twist", "y", twist_ys, False),
            ("skirt_f", "x", skirt_f_xs, False),
            ("skirt_f", "y", skirt_f_ys, False),
            ("skirt_f", "scaleX", skirt_f_sxs, False),
            ("skirt_f", "rotation", skirt_f_rots, False),
            ("skirt_b", "x", skirt_b_xs, False),
            ("skirt_b", "y", skirt_b_ys, False),
            ("skirt_b", "scaleX", skirt_b_sxs, False),
            ("skirt_b", "rotation", skirt_b_rots, False),
            ("shoulder_f", "x", sf_xs, False),
            ("shoulder_f", "y", sf_ys, False),
            ("shoulder_b", "x", sb_xs, False),
            ("shoulder_b", "y", sb_ys, False),
            ("arm_f_upper", "rotation", afu_rots, False),
            ("arm_f_lower", "rotation", afl_rots, False),
            ("arm_b_upper", "rotation", abu_rots, False),
            ("arm_b_lower", "rotation", abl_rots, False),
            ("ear_f_1", "rotation", ef1_rots, False),
            ("ear_f_2", "rotation", ef2_rots, False),
            ("ear_b_1", "rotation", eb1_rots, False),
            ("ear_b_2", "rotation", eb2_rots, False),
            ("tail_1", "rotation", t1_rots, False),
            ("tail_2", "rotation", t2_rots, False),
            ("tail_3", "rotation", t3_rots, False),
            ("cape_1", "rotation", c1_rots, False),
            ("cape_2", "rotation", c2_rots, False),
            ("cape_3", "rotation", c3_rots, False),
            ("ik_foot_f", "x", fx_list, True),
            ("ik_foot_f", "y", fy_list, True),
            ("ik_foot_b", "x", bx_list, True),
            ("ik_foot_b", "y", by_list, True),
            ("leg_f_foot", "rotation", frot_list, True),
            ("leg_f_foot", "scaleX", fsx_list, True),
            ("leg_f_foot", "scaleY", fsy_list, True),
            ("leg_b_foot", "rotation", brot_list, True),
            ("leg_b_foot", "scaleX", bsx_list, True),
            ("leg_b_foot", "scaleY", bsy_list, True),
        ]
        for bname, prop, vals, is_lin in run_timelines:
            await call_ok(
                client,
                "set_keys",
                {
                    "animation": "run",
                    "target": "bone",
                    "id": bones_by_name[bname]["id"],
                    "property": prop,
                    "keys": make_keys(run_times, vals, linear=is_lin),
                    "replace": True,
                },
            )

        # Blink in run: F21 half (idx 20 = 0.8333s), F22-F23 closed (idx 21-22 = 0.8750-0.9167s), F24 half (idx 23 = 0.9583s)
        run_blink_keys = [
            {"time": 0.0000, "value": "head"},
            {"time": 0.8323, "value": "head_half"},
            {"time": 0.8740, "value": "head_closed"},
            {"time": 0.9573, "value": "head_half"},
            {"time": 0.9990, "value": "head"},
        ]
        await call_ok(
            client,
            "set_keys",
            {
                "animation": "run",
                "target": "slot",
                "id": head_slot_id,
                "property": "attachment",
                "keys": run_blink_keys,
                "replace": True,
            },
        )
        print(f"Authored `run` ({RUN_FRAMES}f @ {FPS}fps = {run_dur}s).")

        # =====================================================================
        # 2. IDLE ANIMATION (36 frames = 1.5s loop @ 24 FPS)
        # =====================================================================
        idle_dur = round(IDLE_FRAMES / float(FPS), 4)
        await call_ok(client, "create_animation", {"name": "idle", "duration": idle_dur})
        idle_times = [round(i / float(FPS), 4) for i in range(IDLE_FRAMES + 1)]

        i_pelvis_y, i_chest_sx, i_chest_sy = [], [], []
        i_head_r, i_skirt_f_r, i_skirt_b_r = [], [], []
        i_afu_r, i_abu_r = [], []
        i_ef1_r, i_ef2_r, i_eb1_r, i_eb2_r = [], [], [], []
        i_t1_r, i_t2_r, i_t3_r = [], [], []
        i_c1_r, i_c2_r, i_c3_r = [], [], []
        i_ff_r, i_bf_r = [], []

        ik_fx0, ik_fy0 = float(RIG["ik_f_w"][0]), float(RIG["ik_f_w"][1])
        ik_bx0, ik_by0 = float(RIG["ik_b_w"][0]), float(RIG["ik_b_w"][1])

        for i in range(IDLE_FRAMES + 1):
            u = (i % IDLE_FRAMES) / float(IDLE_FRAMES)
            breath = 0.5 - 0.5 * math.cos(2.0 * math.pi * u)  # 0..1 smooth breath cycle
            breath_lag = 0.5 - 0.5 * math.cos(2.0 * math.pi * (u - 2.0 / IDLE_FRAMES))

            py = REST_PELVIS_Y - 2.2 * breath
            i_pelvis_y.append(py)
            # Soft breathing squash & stretch on chest (remember chest local X is UP, local Y is LEFT!)
            i_chest_sx.append(1.0 + 0.028 * (breath - 0.5) * 2.0)
            i_chest_sy.append(1.0 - 0.022 * (breath - 0.5) * 2.0)
            i_head_r.append(HEAD_R0 + 1.8 * math.sin(2.0 * math.pi * (u - 0.08)))

            # Hem sways slightly with breathing
            i_skirt_f_r.append(SKIRT_F_R0 + 3.8 * math.sin(2.0 * math.pi * (u - 0.10)))
            i_skirt_b_r.append(SKIRT_B_R0 - 3.2 * math.sin(2.0 * math.pi * (u - 0.14)))

            # Gentle arm breathing sway
            i_afu_r.append(AFU_R0 + 3.5 * breath_lag)
            i_abu_r.append(ABU_R0 - 3.0 * breath_lag)

            # One ear flick around F28 (idx 27 -> u = 27/36 = 0.75) with lag + overshoot!
            dt_flick = (i - 27.0)
            flick_base = -22.0 * math.exp(-((dt_flick) / 1.4) ** 2) + 7.0 * math.exp(-((dt_flick - 2.8) / 1.8) ** 2)
            flick_tip = -26.0 * math.exp(-((dt_flick - 0.9) / 1.5) ** 2) + 9.0 * math.exp(-((dt_flick - 3.6) / 1.9) ** 2)

            i_ef1_r.append(EF1_R0 + 2.5 * math.sin(2.0 * math.pi * (u - 0.15)) + flick_base)
            i_ef2_r.append(EF2_R0 + 3.0 * math.sin(2.0 * math.pi * (u - 0.22)) + flick_tip)
            i_eb1_r.append(EB1_R0 + 2.2 * math.sin(2.0 * math.pi * (u - 0.20)))
            i_eb2_r.append(EB2_R0 + 2.8 * math.sin(2.0 * math.pi * (u - 0.28)))

            # Tail S-wave (kept cleanly clear of cheek fur across all 36 frames so tail never pinches -> 0 idle holes!)
            i_t1_r.append(T1_R0 + 6.5 + 5.0 * math.sin(2.0 * math.pi * u))
            i_t2_r.append(T2_R0 + 7.5 + 8.0 * math.sin(2.0 * math.pi * (u - 0.18)))
            i_t3_r.append(T3_R0 + 5.5 + 11.0 * math.sin(2.0 * math.pi * (u - 0.36)))

            # Cape gentle sway
            i_c1_r.append(C1_R0 + 4.0 * math.sin(2.0 * math.pi * (u - 0.10)))
            i_c2_r.append(C2_R0 + 6.0 * math.sin(2.0 * math.pi * (u - 0.25)))
            i_c3_r.append(C3_R0 + 7.5 * math.sin(2.0 * math.pi * (u - 0.40)))

            # Keep planted paws flat on ground as pelvis bobs gently
            _, shn_f = solve_2bone_ik_angles(HIP_F_OFF[0], py + HIP_F_OFF[1], ik_fx0, ik_fy0, L1, L2)
            _, shn_b = solve_2bone_ik_angles(HIP_B_OFF[0], py + HIP_B_OFF[1], ik_bx0, ik_by0, L1, L2)
            i_ff_r.append(norm_deg(-shn_f))
            i_bf_r.append(norm_deg(-shn_b))

        idle_timelines = [
            ("pelvis", "y", i_pelvis_y, False),
            ("chest", "scaleX", i_chest_sx, False),
            ("chest", "scaleY", i_chest_sy, False),
            ("head", "rotation", i_head_r, False),
            ("skirt_f", "rotation", i_skirt_f_r, False),
            ("skirt_b", "rotation", i_skirt_b_r, False),
            ("arm_f_upper", "rotation", i_afu_r, False),
            ("arm_b_upper", "rotation", i_abu_r, False),
            ("ear_f_1", "rotation", i_ef1_r, False),
            ("ear_f_2", "rotation", i_ef2_r, False),
            ("ear_b_1", "rotation", i_eb1_r, False),
            ("ear_b_2", "rotation", i_eb2_r, False),
            ("tail_1", "rotation", i_t1_r, False),
            ("tail_2", "rotation", i_t2_r, False),
            ("tail_3", "rotation", i_t3_r, False),
            ("cape_1", "rotation", i_c1_r, False),
            ("cape_2", "rotation", i_c2_r, False),
            ("cape_3", "rotation", i_c3_r, False),
            ("leg_f_foot", "rotation", i_ff_r, True),
            ("leg_b_foot", "rotation", i_bf_r, True),
        ]
        for bname, prop, vals, is_lin in idle_timelines:
            await call_ok(
                client,
                "set_keys",
                {
                    "animation": "idle",
                    "target": "bone",
                    "id": bones_by_name[bname]["id"],
                    "property": prop,
                    "keys": make_keys(idle_times, vals, linear=is_lin),
                    "replace": True,
                },
            )

        # Blink in idle: F17 half (idx 16 = 0.6667s), F18-F19 closed (idx 17-18 = 0.7083-0.7500s), F20 half (idx 19 = 0.7917s)
        idle_blink_keys = [
            {"time": 0.0000, "value": "head"},
            {"time": 0.6657, "value": "head_half"},
            {"time": 0.7073, "value": "head_closed"},
            {"time": 0.7907, "value": "head_half"},
            {"time": 0.8323, "value": "head"},
        ]
        await call_ok(
            client,
            "set_keys",
            {
                "animation": "idle",
                "target": "slot",
                "id": head_slot_id,
                "property": "attachment",
                "keys": idle_blink_keys,
                "replace": True,
            },
        )
        print(f"Authored `idle` ({IDLE_FRAMES}f @ {FPS}fps = {idle_dur}s).")

        # =====================================================================
        # 3. BLINK ANIMATION (6 frames = 0.25s @ 24 FPS, head-slot only)
        # =====================================================================
        blink_dur = round(BLINK_FRAMES / float(FPS), 4)
        await call_ok(client, "create_animation", {"name": "blink", "duration": blink_dur})
        blink_only_keys = [
            {"time": 0.0000, "value": "head"},
            {"time": 0.0407, "value": "head_half"},    # F2
            {"time": 0.0823, "value": "head_closed"},  # F3-F4
            {"time": 0.1657, "value": "head_half"},    # F5
            {"time": 0.2073, "value": "head"},         # F6
        ]
        await call_ok(
            client,
            "set_keys",
            {
                "animation": "blink",
                "target": "slot",
                "id": head_slot_id,
                "property": "attachment",
                "keys": blink_only_keys,
                "replace": True,
            },
        )
        print(f"Authored `blink` ({BLINK_FRAMES}f @ {FPS}fps = {blink_dur}s).")

        # =====================================================================
        # 4. STATE MACHINE: leopard_locomotion (idle <-> run)
        # =====================================================================
        await call_ok(client, "create_state_machine", {"name": "leopard_locomotion"})
        await call_ok(
            client,
            "add_input",
            {"stateMachine": "leopard_locomotion", "name": "is_running", "type": "bool", "default": False},
        )
        await call_ok(
            client,
            "add_state",
            {
                "stateMachine": "leopard_locomotion",
                "name": "idle",
                "animation": "idle",
                "loop": True,
                "entry": True,
                "x": 160,
                "y": 80,
            },
        )
        await call_ok(
            client,
            "add_state",
            {
                "stateMachine": "leopard_locomotion",
                "name": "run",
                "animation": "run",
                "loop": True,
                "x": 360,
                "y": 80,
            },
        )
        await call_ok(
            client,
            "add_transition",
            {
                "stateMachine": "leopard_locomotion",
                "from": "idle",
                "to": "run",
                "duration": 0.1,
                "conditions": [{"input": "is_running", "op": "==", "value": True}],
            },
        )
        await call_ok(
            client,
            "add_transition",
            {
                "stateMachine": "leopard_locomotion",
                "from": "run",
                "to": "idle",
                "duration": 0.1,
                "conditions": [{"input": "is_running", "op": "==", "value": False}],
            },
        )
        print("Created state machine `leopard_locomotion` (idle <-> run).")

        await call_ok(client, "save_project", {})
        val_payload, _ = await call_ok(client, "validate", {})
        print("VALIDATE:", val_payload)
        assert "No issues" in str(val_payload), f"Validation issues: {val_payload}"


if __name__ == "__main__":
    asyncio.run(main())
