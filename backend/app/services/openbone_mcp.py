from __future__ import annotations

import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings
from app.security import assert_within, safe_resolve

PATH_ARG_KEYS = frozenset(
    {
        "path",
        "out",
        "file",
        "image",
        "src",
        "output",
        "input",
        "saveTrack",
        "atlas",
        "images",
        "other",
    }
)
_PROJECT_TOOLS = frozenset(
    {
        "new_project",
        "open_project",
        "save_project",
        "auto_rig",
        "validate",
        "get_guide",
        "get_summary",
        "get_document",
        "undo",
        "redo",
    }
)
SECONDARY_MOTION_KEYWORDS = (
    "hair",
    "cape",
    "tail",
    "skirt",
    "ribbon",
    "cloth",
    "scarf",
    "cloak",
)
_GROUP_PREFIX_RE = re.compile(r"^\[([a-zA-Z0-9_-]+)\]\s*")
_STDIO_LINE_LIMIT = 32 * 1024 * 1024  # 32 MiB for base64 PNG/GIF responses


class OpenBoneMcpError(RuntimeError):
    """Raised when the OpenBone MCP stdio server fails or returns a JSON-RPC error."""


def _sanitize_path_value(value: str, project_dir: Path) -> str:
    if not value or "\x00" in value:
        raise ValueError("Path argument must be non-empty and contain no null bytes")
    if value.startswith(("/", "\\")) or Path(value).is_absolute():
        resolved = assert_within(project_dir, Path(value))
    else:
        resolved = safe_resolve(project_dir, value)
    return str(resolved)


def _sanitize_node(value: Any, project_dir: Path) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if key in PATH_ARG_KEYS and isinstance(item, str):
                cleaned[key] = _sanitize_path_value(item, project_dir)
            elif key == "document" and isinstance(item, str) and not item.lstrip().startswith("{"):
                cleaned[key] = _sanitize_path_value(item, project_dir)
            else:
                cleaned[key] = _sanitize_node(item, project_dir)
        return cleaned
    if isinstance(value, list):
        return [_sanitize_node(item, project_dir) for item in value]
    return value


def sanitize_tool_paths(arguments: dict[str, Any], project_dir: Path) -> dict[str, Any]:
    """Ensure every path-like argument stays strictly inside `project_dir`."""
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be a JSON object")
    resolved_root = project_dir.resolve()
    result = _sanitize_node(arguments, resolved_root)
    assert isinstance(result, dict)
    return result


def group_tools(tools: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group OpenBone MCP tools by their [group] description prefix or functional bucket."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for tool in tools:
        name = str(tool.get("name", ""))
        desc = str(tool.get("description", ""))
        match = _GROUP_PREFIX_RE.match(desc)
        if match:
            bucket = match.group(1)
        elif name.startswith(("render_", "inspect_", "simulate_")):
            bucket = "preview"
        elif name.startswith("export_") or name == "pack_atlas":
            bucket = "export"
        elif name.startswith(("import_", "process_")):
            bucket = "media"
        elif name in _PROJECT_TOOLS:
            bucket = "project"
        else:
            bucket = "other"
        groups.setdefault(bucket, []).append(tool)
    return groups


def extract_text_payload(result: dict[str, Any]) -> Any:
    """Extract and optionally JSON-decode text blocks from an MCP tool result."""
    blocks = result.get("content") or []
    texts = [
        str(block.get("text", ""))
        for block in blocks
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    joined = "\n".join(t for t in texts if t).strip()
    if not joined:
        return None
    try:
        return json.loads(joined)
    except json.JSONDecodeError:
        return joined


def extract_image_bytes(result: dict[str, Any]) -> tuple[bytes, str] | None:
    """Extract the first base64-encoded image block from an MCP tool result."""
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "image" and block.get("data"):
            raw = base64.b64decode(str(block["data"]))
            mime = str(block.get("mimeType") or "image/png")
            return raw, mime
    return None


class OpenBoneMcpClient:
    """Async stdio JSON-RPC 2.0 client for the OpenBone MCP server."""

    def __init__(
        self,
        settings: Settings | None = None,
        project_path: Path | None = None,
        use_bridge: bool = False,
        bridge_port: int | None = None,
        command: list[str] | None = None,
        cwd: Path | None = None,
        timeout: float = 60.0,
    ) -> None:
        self._settings = settings or get_settings()
        self._project_path = project_path
        self._use_bridge = use_bridge
        self._bridge_port = bridge_port or self._settings.openbone_bridge_port
        self._command = command
        self._cwd = cwd
        self._timeout = timeout

        self._proc: asyncio.subprocess.Process | None = None
        self._next_id = 1
        self._lock = asyncio.Lock()
        self.server_info: dict[str, Any] = {}

    def _build_command(self) -> tuple[list[str], str | None]:
        if self._command is not None:
            return list(self._command), str(self._cwd) if self._cwd is not None else None
        cmd = ["pnpm", "exec", "tsx", "packages/mcp/src/bin.ts"]
        if self._project_path is not None:
            cmd.extend(["--project", str(self._project_path)])
        if self._use_bridge:
            cmd.extend(["--bridge-port", str(self._bridge_port)])
        else:
            cmd.append("--no-bridge")
        cwd = self._cwd or self._settings.openbone_dir
        return cmd, str(cwd)

    async def __aenter__(self) -> OpenBoneMcpClient:
        await self.start()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    async def start(self) -> None:
        if self._proc is not None:
            return
        cmd, cwd = self._build_command()
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=cwd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=_STDIO_LINE_LIMIT,
            )
        except OSError as exc:
            raise OpenBoneMcpError(f"Failed to launch OpenBone MCP ({cmd[0]}): {exc}") from exc
        try:
            init_result = await self._request(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "ezy-rig", "version": "2.0.0"},
                },
            )
            self.server_info = dict(init_result.get("serverInfo") or {})
            await self._notify("notifications/initialized")
        except Exception:
            await self.close()
            raise

    async def _write_message(self, payload: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise OpenBoneMcpError("OpenBone MCP process is not running")
        encoded = (json.dumps(payload) + "\n").encode("utf-8")
        try:
            self._proc.stdin.write(encoded)
            await self._proc.stdin.drain()
        except OSError as exc:
            raise OpenBoneMcpError(f"Failed writing to OpenBone MCP stdin: {exc}") from exc

    async def _read_response(self, expected_id: int) -> dict[str, Any]:
        if self._proc is None or self._proc.stdout is None:
            raise OpenBoneMcpError("OpenBone MCP stdout is unavailable")
        while True:
            raw = await self._proc.stdout.readline()
            if not raw:
                stderr_text = ""
                if self._proc.stderr is not None:
                    try:
                        stderr_bytes = await asyncio.wait_for(self._proc.stderr.read(), timeout=0.5)
                        stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
                    except Exception:
                        pass
                detail = f": {stderr_text}" if stderr_text else ""
                raise OpenBoneMcpError(f"OpenBone MCP closed stdout unexpectedly{detail}")
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict) and msg.get("id") == expected_id:
                return msg

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        async with self._lock:
            await self._write_message(payload)

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            req_id = self._next_id
            self._next_id += 1
            await self._write_message(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "method": method,
                    "params": params,
                }
            )
            try:
                msg = await asyncio.wait_for(self._read_response(req_id), timeout=self._timeout)
            except asyncio.TimeoutError as exc:
                raise OpenBoneMcpError(
                    f"OpenBone MCP request '{method}' timed out after {self._timeout}s"
                ) from exc
        if "error" in msg and msg["error"] is not None:
            err = msg["error"]
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise OpenBoneMcpError(f"MCP error in {method}: {message}")
        result = msg.get("result")
        return result if isinstance(result, dict) else {}

    async def list_tools(self) -> list[dict[str, Any]]:
        result = await self._request("tools/list", {})
        tools = result.get("tools")
        return list(tools) if isinstance(tools, list) else []

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await self._request(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
        )

    async def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None and not proc.stdin.is_closing():
                proc.stdin.close()
        except Exception:
            pass
        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                        await proc.wait()
                    except Exception:
                        pass
