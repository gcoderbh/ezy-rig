# 2D Rigging & Animation Quality Checklist (Ezy-Rig v2 / OpenBone)

Last updated: 2026-12-13

Apply EVERY item below automatically whenever building or polishing a 2D character rig in Ezy-Rig v2 (OpenBone + sprite-gen), without waiting for the owner to re-specify them.

---

## 1. Art Generation & Edge Cleanup
- **Master Blueprint first:** Always generate a clean 3/4-right Master Blueprint on pure flat `#FF00FF` matching the reference's exact art style and head-to-body ratio (e.g. ~5.5-head athletic humanoid, ~2.3-head chibi brawler).
- **Reference-locked articulated parts:** Generate modular parts directly from the Master Blueprint so line weight, brushwork, lighting, and proportions match 100%.
- **Near/far depth shading:** Shade far-side limbs (`arm_back`, `thigh_back`, `shin_back`) ~16–20% darker for crisp silhouette readability.
- **Zero purple halo:** Clean every part via real `sprite-gen` chroma-key + 32-color `decontam` (`0.000%` magenta halo — never naive RGB distance).

## 2. Anatomy, Grounding & Joint Engineering
- **Side-Scroller Facing Angle Rule (`~65–75°` True Side-3/4 Right):** NEVER rig a side-scrolling `walk`/`run` with a wide front-3/4 (`~20–35°`) torso/head! A wide front-facing torso makes the belt buckle face the camera, forces the near arm onto the middle of the belly, and makes running read like crab-walking. For side-scroller locomotion, design `torso_body` in a **slimmer side-3/4 right profile** (chest forward-right, curved back on the left, belt buckle shifted near the right front edge) and turn `head` cleanly right with proper far-eye/ear foreshortening.
- **Distinct LEFT vs RIGHT hands & Never Blindly Flip Curved Arms:** Never mirror or reuse a right hand/arm for the far left arm. The far left hand MUST show anatomically accurate inner/palm side with thumb tucked inward. Also **never blindly horizontally flip a curved `arm_front`**—reversing elbow/wrist curvature makes the arm look broken ("แขนหัก") when swinging! Keep natural arm curvature aligned with the side flank.
- **Grounded head/neck:** Seat the head snugly onto the shoulders/collar/scarf — never leave a floating gap.
- **Consistent right-facing feet:** Both near and far feet/boots/paws/talons MUST face strictly right at the same angle and sit level on the ground line (`y = 0`).
- **Tail / cape / scarf placement & physics:** Attach tails cleanly at tailbone/lower-back waist level (never sagging low between thighs). Bind tails, capes, and scarf ribbons with **Weighted Mesh + Physics Constraints** (`trace_mesh` + `auto_weights` + `smooth_weights`).
- **Seamless concentric knees & elbows:**
  - Draw `thigh` (or trouser cuff) **IN FRONT OF** `shin` (sleeve draw order).
  - Taper shin tops cleanly (no protruding top-front knee bulb).
  - Place knee pivots concentrically inside the overlap circle so knees bend smoothly from `0°` to `100°` without flaring or gapping.

## 3. Silky 24 FPS Animation & Zero-Drift Gait IK
- **Default framerate = 24 FPS** across all clips (unless owner specifically asks for low-FPS retro pixel art).
- **Zero-Drift Locomotion (`walk` / `run`):**
  - `max_foot_drift_px = 0.0`, `ik_clamps = 0`, `max_reach_ratio <= 0.96`.
  - Planted stance feet move at exact `-stride / duration` with flat counter-rotated soles and equal ground-line height on BOTH near and far feet (no back-foot toe-dip below the ground line).
  - Verify mathematically and visually with a world-space `travel.png` strip.
- **Athletic `run` dynamics:** Include true airborne flight phase (`stance ~ 0.36–0.40`, both feet clearly off ground), forward torso lean, synced hip bounce, head counter-stabilization, opposite-phase bent-elbow arm pumping, and billowing weighted-mesh tail/scarf/cape.
- **Alive `idle` (36f @ 24 FPS = `1.50s`):** Planted feet (`0.0px` drift), weighty breathing bounce, phase-shifted head/arm sway, continuous figure-S weighted-mesh wave on tail/scarf/cape.

## 4. Natural Eye Blinking (Default for Every Character with Visible Eyes!)
- **Always include eye blinking by default** unless the character wears a fully closed helmet/mask.
- **Zero-Jitter Eye-Region Composite:**
  - Generate `head_half` (50% closed) and `head_closed` (100% curved eyelid crease) matching `head_open`.
  - Clean via `sprite-gen decontam` (`0.000%` magenta halo), align sub-pixel to `head_open.png`, and composite **ONLY the eye socket + eyelid** (feathered alpha mask) onto a copy of `head_open.png` → **`0px` diff outside eye box**, zero crest/beak/outline jitter!
- **Natural 24 FPS Blink Cadence (`open -> half -> closed -> closed -> half -> open`):**
  - `idle` (`36f @ 24 FPS = 1.50s`): 1 blink near the middle (4 frames: 1 half, 2 closed, 1 half).
  - `run` / `walk`: Blink roughly once every `1.3–1.8s` (for fast short chibi strides like 16f, use a 2-stride `32f @ 24 FPS = 1.33s` loop with 1 blink in stride 2 so it never looks frantic).
  - Always include a standalone `blink` clip (`6f @ 24 FPS`) keying ONLY the `head` slot attachment for Godot 4 independent overlay playback.
  - Guard 24 FPS step-boundary float epsilon on slot attachment keys so no half/closed frame is skipped on render.

## 5. Mandatory Iterative Self-Audit Loop & Continuous Learning (Never Stop at First Pass!)
- **Visual Checkpoint #1 (Before Animating):** Render & visually inspect `setup_bones.png` (likeness, proportions, grounded head, distinct left/right hands, knee overlap, tail height, level right-facing feet).
- **Visual Checkpoint #2 (Strict Animation Director Audit After EVERY Pass):** Visually inspect contact sheet, `travel.png`, `blink_closeup.png` / blink strip, `idle_sheet.png`, and GIF frames across EVERY criterion:
  - **Chibi Round-Body Rigging Rule (`~1.8–2.2 heads`):**
    1. Place BOTH legs cleanly **behind `torso_body`'s lower belly rim** so NO outlined thigh oval cuts across the belly.
    2. **Ultra-Chibi Paw-Only Rule (NO Extra Thigh Lumps & Tuck Ankles Snugly!):** If the Master Blueprint's chubby belly already forms the hips/thighs and only tiny paws emerge underneath, **DO NOT attach separate `thigh` sprite slots at all!** Keep the compact 2-bone IK skeleton underneath for smooth motion, and render **ONLY the two clean paws (`foot_front` & `foot_back`)** tucked deeply under the lower belly rim so **only the cute stubby paws peek out (hide long bare ankle stems under the belly fur!)**—preventing frog-squat knees, thigh-fur ground scraping, leggy proportions, and "extra third grey blob" artifacts!
    3. **Warm Subtle Far-Limb Shading & Strict Foot-Size Parity:** For warm pastel/pink paws and cream limbs (`foot_back`, `arm_back`), apply ONLY a subtle **~8–12% warm-tinted shadow** (never darken >20% into muddy grey). Lock `foot_front` and `foot_back` to **100% identical scale/dimensions** (`scaleX`, `scaleY`, `width`, `height`, and bone scale) so feet never look mismatched in size!
    4. **Pelvis Centerline & True Leg Crossover Rule (CRITICAL!):** In a side-3/4 right rig, place `leg_f_thigh` and `leg_b_thigh` hip roots **close together on the lower pelvis centerline (`<= 8–10u` apart, NEVER `30–45u` apart!)**. Wide hip-root separation traps `foot_front` behind the belly and `foot_back` in front, preventing true leg crossover in `run`! Keep hip roots centered (use IK foot X offsets in `idle` for clean standing separation), and verify in `run` that **BOTH `foot_front` and `foot_back` reach identically far FORWARD past the front belly edge AND identically far BACKWARD behind the rump**, crossing cleanly past each other twice per stride in exact contra-rotation with `shoulder_f`/`shoulder_b`!
    5. **2.5D Weighted-Mesh Torso/Shoulder Contra-Rotation Twist (Eliminate Rigid Cardboard Look!):** For running/walking, NEVER leave `torso_body` as a rigid 1-bone cutout! Bind `torso_body` as a **Weighted Mesh** driven by `pelvis_waist`, `chest_twist`, `shoulder_f_ctrl` (parent of `arm_f`), and `shoulder_b_ctrl` (parent of `arm_b`), and animate **contra-rotation**: when the front leg kicks back, drive `shoulder_f_ctrl` strongly forward (+X) while retracting `shoulder_b_ctrl` (-X) so the near shoulder, chest, and scarf visibly twist forward in 2.5D; reverse when the front leg reaches forward! Optionally add a 2-bone weighted soft elbow bend on `arm_front` so arms swing organically without stiffness.
    3. **Seamless Near-Arm Shoulder:** Softly feather ONLY the upper-inner shoulder outline on `arm_front` so shoulder fur blends organically into the torso (no pasted sticker semicircle), pivot high right beneath the collar/scarf so forward swings clear the belt buckle, angle `arm_front` forward, and pump full opposite-phase with `arm_back`.
    4. **Dynamic Sprint Momentum:** Clear forward run lean (~14–18° toward run direction) with counter-leveled head, explicit phase-delayed secondary bounce keyframes (+ physics) on ears/head/tail/cape/scarf, and wide unobstructed paw separation during airborne hops.
  - **Silhouette & Motion Quality:** Zero clipping of crest/ears/tail/scarf/cape/weapons/feet across all frames; zero purple halo; zero knee flare or ankle-tube seam; zero head jitter on blink; both front & back feet level on ground line (`drift = 0.0px`, `ik_clamps = 0`).
  - **Iterate Until Genuinely Complete:** If ANY flaw or stiffness is spotted, diagnose the exact root cause, dispatch a targeted fix pass, and re-audit visually until every single frame reads naturally and cleanly!
  - **Update Knowledge Continuously:** Whenever a new failure mode or animation technique is discovered during an audit, immediately record it in this checklist (and `MEMORY.md` if it's a core rule) so future characters nail it on pass 1!
- **Godot 4 Exports:** Always export `.obone`, `.obonb`, and 24 FPS Godot 4 `.tres` (`SpriteFrames`) / `.tscn` / PNG atlas ZIP, keeping `git status` clean.
