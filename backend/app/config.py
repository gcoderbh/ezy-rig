from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    workspace_root: Path
    engines_root: Path
    openbone_dir: Path
    sprite_forge_dir: Path
    agy_bin: str
    agy_default_model: str
    openbone_editor_url: str
    openbone_bridge_port: int


def get_settings() -> Settings:
    workspace_root = Path(
        os.getenv("EZY_RIG_WORKSPACE_ROOT", str(REPO_ROOT / "workspace_data"))
    ).resolve()
    engines_root = Path(
        os.getenv("EZY_RIG_ENGINES_ROOT", str(REPO_ROOT / "engines"))
    ).resolve()
    openbone_dir = Path(
        os.getenv("EZY_RIG_OPENBONE_DIR", str(engines_root / "open-bone"))
    ).resolve()
    sprite_forge_dir = Path(
        os.getenv("EZY_RIG_SPRITE_FORGE_DIR", str(Path.home() / ".claude" / "skills"))
    ).expanduser().resolve()
    agy_bin = os.getenv("EZY_RIG_AGY_BIN", "/Users/mbkkprajukk/.local/bin/agy")
    agy_default_model = os.getenv("EZY_RIG_AGY_DEFAULT_MODEL", "gemini-4-neon-medium")
    openbone_editor_url = os.getenv("EZY_RIG_OPENBONE_EDITOR_URL", "http://127.0.0.1:5174")
    openbone_bridge_port = int(os.getenv("EZY_RIG_OPENBONE_BRIDGE_PORT", "7717"))
    return Settings(
        workspace_root=workspace_root,
        engines_root=engines_root,
        openbone_dir=openbone_dir,
        sprite_forge_dir=sprite_forge_dir,
        agy_bin=agy_bin,
        agy_default_model=agy_default_model,
        openbone_editor_url=openbone_editor_url,
        openbone_bridge_port=openbone_bridge_port,
    )
