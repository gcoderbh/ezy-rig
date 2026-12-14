# Chibi Snow Leopard v3 Pipeline Scripts

End-to-end rigging, 24 FPS animation, verification, and Godot 4 export scripts for `showcase/chibi-snow-leopard-v3`.

## Pipeline Steps

1. `leopard_v3_step1_layers.py` — Clean blueprint and modular part plates into aligned RGBA layers.
2. `leopard_v3_step2_rig.py` — Build the OpenBone skeleton, weighted meshes, 2-bone leg IK, and physics constraints (`leopard_v3.obone`).
3. `leopard_v3_step3_animate.py` — Author 24 FPS `idle`, `run`, and `blink` animations with Zero-Drift Leg IK.
4. `leopard_v3_step4_verify.py` — Render verification GIFs, rest overlays, and motion audits.
5. `leopard_v3_step5_export.py` — Validate the rig and export `.obone`, `.obonb`, and Godot 4 spritesheet ZIPs (`1x` and `0.5x`).

## Regenerating the Full 1x Godot 4 Spritesheet ZIP

The full 1x blueprint-scale export (`leopard_v3_godot_spritesheet.zip`, ~102 MB) exceeds GitHub's 100 MB per-file limit and is omitted from git (`showcase/chibi-snow-leopard-v3/leopard_v3_godot_spritesheet_05x.zip` is committed instead).

To regenerate both the 1x (`scale=2.0`) and 0.5x (`scale=1.0`) Godot 4 spritesheet ZIPs directly from the committed rig:

```bash
./scripts/setup.sh
cd backend && uv run python ../scripts/leopard_v3/leopard_v3_step5_export.py \
  --obone ../showcase/chibi-snow-leopard-v3/leopard_v3.obone \
  --out-dir ../workspace_data/exports/leopard_v3
```

## Configuration

All scripts resolve paths relative to the repository root and accept optional environment variables:

- `LEOPARD_V3_WORK_DIR` — Working directory for intermediate manifests and renders (default: `workspace_data/leopard_v3_work`).
- `LEOPARD_V3_INPUT_DIR` — Source plates directory for Step 1 (default: `$LEOPARD_V3_WORK_DIR/inputs`).
- `LEOPARD_V3_PREV_DIR` — Optional previous-run directory for side-by-side comparison in Step 4 (default: `$LEOPARD_V3_WORK_DIR/prev`).
