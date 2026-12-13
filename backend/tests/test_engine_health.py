from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services import engine_health


class _FakeStreamWriter:
    def __init__(self) -> None:
        self.written: list[bytes] = []
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written.append(data)

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class _FakeStreamReader:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = list(lines)

    async def readline(self) -> bytes:
        if self._lines:
            return self._lines.pop(0)
        return b""


class _FakeAsyncProcess:
    def __init__(
        self,
        stdout_bytes: bytes = b"",
        stderr_bytes: bytes = b"",
        returncode: int = 0,
        stdout_lines: list[bytes] | None = None,
    ) -> None:
        self._stdout_bytes = stdout_bytes
        self._stderr_bytes = stderr_bytes
        self.returncode: int | None = returncode
        self.stdin = _FakeStreamWriter()
        self.stdout = _FakeStreamReader(stdout_lines or [])
        self.stderr = _FakeStreamReader([])
        self.terminated = False
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout_bytes, self._stderr_bytes

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True

    async def wait(self) -> int:
        return self.returncode or 0


def test_engine_health_uses_no_bridge_and_returns_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    init_resp = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "open-bone-mcp", "version": "1.2.3"},
            },
        }
    ).encode() + b"\n"
    tools_resp = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "tools": [
                    {"name": "new_project"},
                    {"name": "auto_rig"},
                    {"name": "export_file"},
                ]
            },
        }
    ).encode() + b"\n"

    async def fake_create_subprocess_exec(*args: str, **kwargs: Any) -> _FakeAsyncProcess:
        recorded_cmds.append(tuple(args))
        if "--version" in args:
            return _FakeAsyncProcess(stdout_bytes=b"agy 0.9.0\n", returncode=0)
        if "--help" in args:
            return _FakeAsyncProcess(stdout_bytes=b"Usage: sprite-gen [OPTIONS]\n", returncode=0)
        if "packages/mcp/src/bin.ts" in args:
            return _FakeAsyncProcess(stdout_lines=[init_resp, tools_resp], returncode=0)
        raise AssertionError(f"Unexpected subprocess command: {args}")

    monkeypatch.setattr(
        engine_health.asyncio, "create_subprocess_exec", fake_create_subprocess_exec
    )
    from app.models import SpriteForgeStatus

    async def fake_probe_sprite_forge(_settings: Any) -> SpriteForgeStatus:
        return SpriteForgeStatus(
            available=True,
            skills_dir="/tmp/skills",
            skills_count=5,
            overall="OK",
            ffmpeg_ok=True,
            numpy_ok=True,
            scipy_ok=True,
            clip_upload_ready=True,
        )

    monkeypatch.setattr(engine_health, "probe_sprite_forge", fake_probe_sprite_forge)

    class _FakeHttpResponse:
        status_code = 200

    class _FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeAsyncClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str) -> _FakeHttpResponse:
            assert url == "http://127.0.0.1:5174"
            return _FakeHttpResponse()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)

    app = create_app()
    client = TestClient(app)
    resp = client.get("/api/engines/status")
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    # Check top-level schema keys
    assert set(payload.keys()) == {
        "agy",
        "sprite_gen",
        "openbone_mcp",
        "openbone_editor",
        "sprite_forge",
    }
    assert payload["sprite_forge"]["available"] is True
    assert payload["sprite_forge"]["scipy_ok"] is True

    assert payload["agy"]["available"] is True
    assert "0.9.0" in payload["agy"]["version"]

    assert payload["sprite_gen"]["available"] is True

    assert payload["openbone_mcp"]["available"] is True
    assert payload["openbone_mcp"]["tool_count"] == 3
    assert payload["openbone_mcp"]["server_version"] == "1.2.3"

    assert payload["openbone_editor"]["available"] is True
    assert payload["openbone_editor"]["url"] == "http://127.0.0.1:5174"

    # Verify --no-bridge was passed to OpenBone MCP probe
    mcp_cmds = [cmd for cmd in recorded_cmds if "packages/mcp/src/bin.ts" in cmd]
    assert len(mcp_cmds) == 1
    assert "--no-bridge" in mcp_cmds[0]
