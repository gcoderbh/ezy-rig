from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services.openbone_mcp import OpenBoneMcpClient, extract_text_payload

SCRATCH_DIR = Path(
    os.environ.get("LEOPARD_V3_WORK_DIR", REPO_ROOT / "workspace_data" / "leopard_v3_work")
).resolve()


def resolve_paths() -> tuple[Path, Path]:
    parser = argparse.ArgumentParser(
        description="Export Chibi Snow Leopard v3 (.obone, .obonb, Godot 4 1x and 0.5x spritesheet ZIPs)."
    )
    parser.add_argument(
        "--obone",
        type=Path,
        default=None,
        help="Path to leopard_v3.obone (defaults to manifest rig.obone_path or showcase/chibi-snow-leopard-v3/leopard_v3.obone).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory for exported files (defaults to manifest project_dir/exports or workspace_data/exports/leopard_v3).",
    )
    args = parser.parse_args()

    manifest_path = SCRATCH_DIR / "leopard_v3_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        default_obone = Path(manifest["rig"]["obone_path"])
        default_exports = Path(manifest["project_dir"]) / "exports"
    else:
        default_obone = REPO_ROOT / "showcase" / "chibi-snow-leopard-v3" / "leopard_v3.obone"
        default_exports = REPO_ROOT / "workspace_data" / "exports" / "leopard_v3"

    obone_path = (args.obone or default_obone).resolve()
    exports_dir = (args.out_dir or default_exports).resolve()
    return obone_path, exports_dir


async def call_ok(client: OpenBoneMcpClient, tool: str, args: dict):
    res = await client.call_tool(tool, args)
    if res.get("isError"):
        raise RuntimeError(f"Tool {tool} failed: {extract_text_payload(res)}")
    return extract_text_payload(res), res


async def main() -> None:
    OBONE_PATH, EXPORTS_DIR = resolve_paths()
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    obone_out = EXPORTS_DIR / "leopard_v3.obone"
    obonb_out = EXPORTS_DIR / "leopard_v3.obonb"
    zip_1x_out = EXPORTS_DIR / "leopard_v3_godot_spritesheet.zip"       # Primary: 1x blueprint scale (scale=2.0 -> 1440x1160 source!)
    zip_05x_out = EXPORTS_DIR / "leopard_v3_godot_spritesheet_05x.zip"  # Extra lightweight: 0.5x blueprint scale (scale=1.0 -> 720x580 source!)

    if OBONE_PATH.resolve() != obone_out.resolve():
        shutil.copy2(OBONE_PATH, obone_out)
        print(f"Copied {obone_out} ({obone_out.stat().st_size} bytes)")

    async with OpenBoneMcpClient(timeout=240.0) as client:
        await call_ok(client, "open_project", {"path": str(OBONE_PATH.resolve())})
        val_payload, _ = await call_ok(client, "validate", {})
        print("VALIDATE:", val_payload)
        assert "No issues" in str(val_payload)

        obonb_payload, _ = await call_ok(
            client,
            "export_file",
            {
                "format": "obonb",
                "out": str(obonb_out.resolve()),
                "embed": True,
            },
        )
        print("export obonb:", obonb_payload)

        zip_1x_payload, _ = await call_ok(
            client,
            "export_file",
            {
                "format": "spritesheet",
                "engine": "godot",
                "fps": 24,
                "scale": 2.0,
                "transparent": True,
                "animations": ["idle", "run", "blink"],
                "out": str(zip_1x_out.resolve()),
            },
        )
        print("export godot zip (1x blueprint scale):", zip_1x_payload)

        zip_05x_payload, _ = await call_ok(
            client,
            "export_file",
            {
                "format": "spritesheet",
                "engine": "godot",
                "fps": 24,
                "scale": 1.0,
                "transparent": True,
                "animations": ["idle", "run", "blink"],
                "out": str(zip_05x_out.resolve()),
            },
        )
        print("export godot zip (0.5x extra):", zip_05x_payload)

    for label, zpath in [("1x (primary)", zip_1x_out), ("0.5x (extra)", zip_05x_out)]:
        with zipfile.ZipFile(zpath) as zf:
            names = zf.namelist()
            tres_names = [n for n in names if n.endswith(".tres")]
            json_names = [n for n in names if n.endswith(".json")]
            assert tres_names, f"No .tres found in {zpath}"
            tres = zf.read(tres_names[0]).decode("utf-8", errors="replace")
            atlas_count = tres.count('type="AtlasTexture"')
            sample_frame = None
            if json_names:
                jd = json.loads(zf.read(json_names[0]))
                fr = jd.get("frames", {})
                sample_frame = next(iter(fr.values())) if isinstance(fr, dict) else (fr[0] if fr else None)
            print(f"Godot ZIP {label} ({zpath.name}): sheets={len(json_names)}, AtlasTexture={atlas_count}, sample={sample_frame}")
            assert atlas_count == 74, f"Expected 74 AtlasTexture frames, got {atlas_count}"

    print(f"Exports verified:\n  {obone_out}\n  {obonb_out}\n  {zip_1x_out}\n  {zip_05x_out}")


if __name__ == "__main__":
    asyncio.run(main())
