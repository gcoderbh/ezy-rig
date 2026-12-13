from __future__ import annotations

import asyncio
import importlib.metadata
import json
import shutil
import sys
from typing import Any

import httpx

from app.config import Settings
from app.models import (
    AgyStatus,
    EngineStatusResponse,
    OpenBoneEditorStatus,
    OpenBoneMcpStatus,
    SpriteGenStatus,
)
from app.services.sprite_forge_bridge import probe_sprite_forge


async def probe_agy(settings: Settings) -> AgyStatus:
    try:
        proc = await asyncio.create_subprocess_exec(
            settings.agy_bin,
            "--version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        if proc.returncode == 0:
            version = (stdout or stderr).decode("utf-8", errors="replace").strip().splitlines()
            return AgyStatus(
                available=True,
                binary_path=settings.agy_bin,
                version=version[0] if version else "unknown",
            )
        err = (stderr or stdout).decode("utf-8", errors="replace").strip()
        return AgyStatus(
            available=False,
            binary_path=settings.agy_bin,
            error=err or f"exit code {proc.returncode}",
        )
    except Exception as exc:
        return AgyStatus(
            available=False,
            binary_path=settings.agy_bin,
            error=str(exc),
        )


async def probe_sprite_gen() -> SpriteGenStatus:
    binary = shutil.which("sprite-gen")
    cmd = [binary, "--help"] if binary else [sys.executable, "-m", "sprite_gen.cli", "--help"]
    cmd_str = " ".join(cmd[:-1])
    try:
        pkg_version: str | None = None
        try:
            pkg_version = importlib.metadata.version("sprite-gen")
        except importlib.metadata.PackageNotFoundError:
            pkg_version = None

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        if proc.returncode == 0:
            return SpriteGenStatus(
                available=True,
                command=cmd_str,
                version=pkg_version,
            )
        err = (stderr or stdout).decode("utf-8", errors="replace").strip()
        return SpriteGenStatus(
            available=False,
            command=cmd_str,
            version=pkg_version,
            error=err or f"exit code {proc.returncode}",
        )
    except Exception as exc:
        return SpriteGenStatus(
            available=False,
            command=cmd_str,
            error=str(exc),
        )


async def _read_jsonrpc_response(
    stdout: asyncio.StreamReader,
    expected_id: int,
) -> dict[str, Any]:
    while True:
        raw = await stdout.readline()
        if not raw:
            raise RuntimeError("OpenBone MCP closed stdout before responding")
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(msg, dict) and msg.get("id") == expected_id:
            return msg


async def probe_openbone_mcp(settings: Settings) -> OpenBoneMcpStatus:
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "pnpm",
            "exec",
            "tsx",
            "packages/mcp/src/bin.ts",
            "--no-bridge",
            cwd=str(settings.openbone_dir),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,
        )
        if proc.stdin is None or proc.stdout is None:
            raise RuntimeError("OpenBone MCP stdio pipes unavailable")

        async def _handshake() -> tuple[str | None, int]:
            assert proc is not None and proc.stdin is not None and proc.stdout is not None
            init_req = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "ezy-rig-health", "version": "2.0.0"},
                },
            }
            proc.stdin.write((json.dumps(init_req) + "\n").encode("utf-8"))
            await proc.stdin.drain()
            init_msg = await _read_jsonrpc_response(proc.stdout, 1)

            notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
            proc.stdin.write((json.dumps(notif) + "\n").encode("utf-8"))
            tools_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
            proc.stdin.write((json.dumps(tools_req) + "\n").encode("utf-8"))
            await proc.stdin.drain()
            tools_msg = await _read_jsonrpc_response(proc.stdout, 2)

            server_info = (init_msg.get("result") or {}).get("serverInfo") or {}
            server_version = server_info.get("version")
            tools = (tools_msg.get("result") or {}).get("tools") or []
            return server_version, len(tools)

        server_version, tool_count = await asyncio.wait_for(_handshake(), timeout=10.0)
        return OpenBoneMcpStatus(
            available=True,
            tool_count=tool_count,
            server_version=server_version,
        )
    except Exception as exc:
        return OpenBoneMcpStatus(
            available=False,
            tool_count=0,
            error=str(exc),
        )
    finally:
        if proc is not None:
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


async def probe_openbone_editor(settings: Settings) -> OpenBoneEditorStatus:
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(settings.openbone_editor_url)
        return OpenBoneEditorStatus(
            available=resp.status_code < 500,
            url=settings.openbone_editor_url,
            status_code=resp.status_code,
        )
    except Exception as exc:
        return OpenBoneEditorStatus(
            available=False,
            url=settings.openbone_editor_url,
            error=str(exc),
        )


async def collect_engine_status(settings: Settings) -> EngineStatusResponse:
    agy, sprite_gen, openbone_mcp, openbone_editor, sprite_forge = await asyncio.gather(
        probe_agy(settings),
        probe_sprite_gen(),
        probe_openbone_mcp(settings),
        probe_openbone_editor(settings),
        probe_sprite_forge(settings),
    )
    return EngineStatusResponse(
        agy=agy,
        sprite_gen=sprite_gen,
        openbone_mcp=openbone_mcp,
        openbone_editor=openbone_editor,
        sprite_forge=sprite_forge,
    )
