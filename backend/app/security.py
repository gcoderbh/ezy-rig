from __future__ import annotations

import re
from pathlib import Path

_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def assert_within(base: Path, target: Path) -> Path:
    """Resolve both paths and ensure `target` is inside (or equal to) `base`."""
    base_resolved = base.resolve()
    target_resolved = target.resolve()
    if not target_resolved.is_relative_to(base_resolved):
        raise ValueError(f"Path '{target}' escapes allowed root '{base_resolved}'")
    return target_resolved


def safe_resolve(base: Path, rel: str) -> Path:
    """Resolve a relative path strictly inside `base`, blocking traversal and absolute paths."""
    if not rel or "\x00" in rel:
        raise ValueError("Relative path must be non-empty and contain no null bytes")
    if rel.startswith(("/", "\\")) or Path(rel).is_absolute():
        raise ValueError(f"Absolute paths are not allowed: '{rel}'")
    candidate = base / rel
    return assert_within(base, candidate)


def validate_slug(value: str) -> str:
    """Validate an identifier slug (project_id, run_name, etc.)."""
    if not value or "\x00" in value or not _SLUG_RE.match(value):
        raise ValueError(f"Invalid identifier slug: '{value}'")
    return value


def sanitize_filename(filename: str) -> str:
    """Sanitize a user-uploaded filename to a safe single path component."""
    if not filename or "\x00" in filename:
        raise ValueError("Filename must be non-empty")
    name = Path(filename).name
    if name in ("", ".", ".."):
        raise ValueError(f"Invalid filename: '{filename}'")
    cleaned = _SAFE_FILENAME_RE.sub("_", name).strip(".")
    if not cleaned:
        raise ValueError(f"Invalid filename after sanitization: '{filename}'")
    return cleaned
