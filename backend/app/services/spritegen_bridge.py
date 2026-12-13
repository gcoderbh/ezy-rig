from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.security import assert_within, safe_resolve, validate_slug
from app.services.job_registry import JobRegistry

_VALID_PROVIDERS = {"codex", "grok", "openai", "higgsfield", "antigravity", "cloud"}
_VALID_DECONTAM = {"off", "auto", "palette"}
_VALID_SEGMENTATION = {"components", "projection"}


def _base_cmd(subcommand: str) -> list[str]:
    return [sys.executable, "-m", "sprite_gen.cli", subcommand]


def _resolve_run_dir(project_dir: Path, run_name: str) -> Path:
    validate_slug(run_name)
    spritegen_root = assert_within(project_dir, project_dir / "spritegen")
    spritegen_root.mkdir(parents=True, exist_ok=True)
    return safe_resolve(spritegen_root, run_name)


def build_spritegen_args(
    subcommand: str,
    *,
    project_dir: Path,
    run_name: str | None = None,
    character_id: str | None = None,
    base_image: str | None = None,
    cell_size: int | None = None,
    style: str | None = None,
    description: str | None = None,
    fit_pixel_unfake: bool | None = None,
    force: bool = False,
    provider: str = "antigravity",
    states: str | None = None,
    model: str | None = None,
    concurrency: int | None = None,
    prompt: str | None = None,
    out_rel: str | None = None,
    refs: list[str] | None = None,
    aspect_ratio: str | None = None,
    transparent: bool = False,
    decontam: str | None = None,
    segmentation: str | None = None,
    allow_slot_fallback: bool = False,
) -> list[str]:
    """Build sanitized argument array for `python -m sprite_gen.cli <subcommand>`."""
    if subcommand == "prepare":
        if not run_name:
            raise ValueError("run_name is required for prepare")
        if not character_id:
            raise ValueError("character_id is required for prepare")
        validate_slug(character_id)
        out_dir = _resolve_run_dir(project_dir, run_name)
        args = [
            *_base_cmd("prepare"),
            "--out-dir",
            str(out_dir),
            "--character-id",
            character_id,
        ]
        if base_image:
            resolved_base = safe_resolve(project_dir, base_image)
            args.extend(["--base-image", str(resolved_base)])
        if cell_size is not None:
            if cell_size <= 0:
                raise ValueError("cell_size must be positive")
            args.extend(["--cell-size", str(cell_size)])
        if style:
            args.extend(["--style", style])
        if description:
            args.extend(["--description", description])
        if fit_pixel_unfake is True:
            args.append("--fit-pixel-unfake")
        elif fit_pixel_unfake is False:
            args.append("--no-fit-pixel-unfake")
        if force:
            args.append("--force")
        return args

    if subcommand == "gen-set":
        if not run_name:
            raise ValueError("run_name is required for gen-set")
        if provider not in _VALID_PROVIDERS:
            raise ValueError(f"Unsupported provider: '{provider}'")
        run_dir = _resolve_run_dir(project_dir, run_name)
        args = [
            *_base_cmd("gen-set"),
            "--run-dir",
            str(run_dir),
            "--provider",
            provider,
        ]
        if states:
            args.extend(["--states", states])
        if model:
            args.extend(["--model", model])
        if concurrency is not None:
            if concurrency <= 0:
                raise ValueError("concurrency must be positive")
            args.extend(["--concurrency", str(concurrency)])
        if force:
            args.append("--force")
        return args

    if subcommand == "gen":
        if provider not in _VALID_PROVIDERS:
            raise ValueError(f"Unsupported provider: '{provider}'")
        if not out_rel:
            raise ValueError("out_rel is required for gen")
        out_path = safe_resolve(project_dir, out_rel)
        args = [
            *_base_cmd("gen"),
            "--provider",
            provider,
            "--out",
            str(out_path),
        ]
        if prompt:
            args.extend(["--prompt", prompt])
        if model:
            args.extend(["--model", model])
        if aspect_ratio:
            args.extend(["--aspect-ratio", aspect_ratio])
        if transparent:
            args.append("--transparent")
        for ref in refs or []:
            resolved_ref = safe_resolve(project_dir, ref)
            args.extend(["--ref", str(resolved_ref)])
        return args

    if subcommand == "extract":
        if not run_name:
            raise ValueError("run_name is required for extract")
        run_dir = _resolve_run_dir(project_dir, run_name)
        args = [*_base_cmd("extract"), "--run-dir", str(run_dir)]
        if states:
            args.extend(["--states", states])
        if decontam:
            if decontam not in _VALID_DECONTAM:
                raise ValueError(f"Invalid decontam mode: '{decontam}'")
            args.extend(["--decontam", decontam])
        if segmentation:
            if segmentation not in _VALID_SEGMENTATION:
                raise ValueError(f"Invalid segmentation mode: '{segmentation}'")
            args.extend(["--segmentation", segmentation])
        if allow_slot_fallback:
            args.append("--allow-slot-fallback")
        return args

    if subcommand == "compose-atlas":
        if not run_name:
            raise ValueError("run_name is required for compose-atlas")
        run_dir = _resolve_run_dir(project_dir, run_name)
        return [*_base_cmd("compose-atlas"), "--run-dir", str(run_dir)]

    raise ValueError(f"Unsupported sprite-gen subcommand: '{subcommand}'")


def _format_sse(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


async def stream_spritegen_command(
    args: list[str],
    cwd: Path,
    job_id: str,
    registry: JobRegistry,
) -> AsyncIterator[str]:
    """Run a sprite-gen command via exec (shell=False) and yield SSE events."""
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    registry.register(job_id, proc)
    yield _format_sse("job_start", {"job_id": job_id, "args": args})

    try:
        assert proc.stdout is not None
        while True:
            raw_line = await proc.stdout.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
            yield _format_sse("log", {"job_id": job_id, "line": line})

        exit_code = await proc.wait()
        if exit_code == 0:
            yield _format_sse("done", {"job_id": job_id, "exit_code": 0, "ok": True})
        elif exit_code < 0:
            yield _format_sse(
                "cancelled",
                {"job_id": job_id, "exit_code": exit_code, "ok": False},
            )
        else:
            yield _format_sse(
                "error",
                {
                    "job_id": job_id,
                    "exit_code": exit_code,
                    "ok": False,
                    "detail": f"Process exited with code {exit_code}",
                },
            )
    except asyncio.CancelledError:
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
        raise
    finally:
        registry.unregister(job_id)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass
class _CurationProcess:
    proc: subprocess.Popen[bytes]
    port: int
    run_dir: Path


class CurationServerManager:
    """Manages local `sprite-gen curation` webview processes per project."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._servers: dict[str, _CurationProcess] = {}

    def start(self, project_id: str, run_dir: Path) -> dict[str, Any]:
        validate_slug(project_id)
        resolved_run = run_dir.resolve()
        if not resolved_run.is_dir():
            raise FileNotFoundError(f"Run directory not found: '{resolved_run}'")

        self.stop(project_id)
        port = _find_free_port()
        cmd = [
            *_base_cmd("curation"),
            "--run-dir",
            str(resolved_run),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-open",
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=str(resolved_run),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
        )
        with self._lock:
            displaced = self._servers.get(project_id)
            self._servers[project_id] = _CurationProcess(
                proc=proc, port=port, run_dir=resolved_run
            )
        if displaced is not None:
            self._terminate_proc(displaced.proc)
        return {
            "running": True,
            "url": f"http://127.0.0.1:{port}",
            "port": port,
            "run_dir": str(resolved_run),
        }

    def stop(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._servers.pop(project_id, None)
        if entry is not None:
            self._terminate_proc(entry.proc)
        return {"running": False, "url": None, "port": None}

    def status(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._servers.get(project_id)
            if entry is None:
                return {"running": False, "url": None, "port": None}
            if entry.proc.poll() is not None:
                self._servers.pop(project_id, None)
                return {"running": False, "url": None, "port": None}
            return {
                "running": True,
                "url": f"http://127.0.0.1:{entry.port}",
                "port": entry.port,
                "run_dir": str(entry.run_dir),
            }

    def stop_all(self) -> None:
        with self._lock:
            entries = list(self._servers.values())
            self._servers.clear()
        for entry in entries:
            self._terminate_proc(entry.proc)

    @staticmethod
    def _terminate_proc(proc: subprocess.Popen[bytes]) -> None:
        if proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
