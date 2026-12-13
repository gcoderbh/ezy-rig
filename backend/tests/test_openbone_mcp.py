from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.openbone_mcp import OpenBoneMcpClient, OpenBoneMcpError, sanitize_tool_paths

# Minimal 1x1 transparent PNG
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)

FAKE_MCP_SERVER_CODE = r"""
import json
import sys

for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    msg_id = msg.get("id")
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "fake-openbone", "version": "0.4.20-test"},
                "capabilities": {"tools": {}},
            },
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    elif method == "notifications/initialized":
        continue
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "tools": [
                    {"name": "new_project", "description": "Start a new project"},
                    {"name": "add_slot", "description": "[rig] Add a slot"},
                ]
            },
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    elif method == "tools/call":
        params = msg.get("params") or {}
        resp = {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {"echo_tool": params.get("name"), "echo_args": params.get("arguments")}
                        ),
                    }
                ]
            },
        }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
"""


def test_sanitize_tool_paths_blocks_escape(tmp_path: Path) -> None:
    proj_dir = (tmp_path / "workspace" / "projects" / "hero-123").resolve()
    proj_dir.mkdir(parents=True)

    # Relative paths and inside-project absolute paths resolve cleanly inside project_dir
    inside_abs = str(proj_dir / "openbone" / "character.obone")
    cleaned = sanitize_tool_paths(
        {
            "path": "openbone/parts/head.png",
            "out": "exports/hero.zip",
            "file": inside_abs,
            "image": "refs/blueprint.png",
            "name": "head",
            "ik": True,
            "nested": {"input": "openbone/parts/arm.png", "output": "openbone/renders/out.png"},
        },
        proj_dir,
    )
    assert cleaned["path"] == str((proj_dir / "openbone" / "parts" / "head.png").resolve())
    assert cleaned["out"] == str((proj_dir / "exports" / "hero.zip").resolve())
    assert cleaned["file"] == str((proj_dir / "openbone" / "character.obone").resolve())
    assert cleaned["image"] == str((proj_dir / "refs" / "blueprint.png").resolve())
    assert cleaned["name"] == "head"
    assert cleaned["ik"] is True
    expected_arm = str((proj_dir / "openbone" / "parts" / "arm.png").resolve())
    expected_out = str((proj_dir / "openbone" / "renders" / "out.png").resolve())
    assert cleaned["nested"]["input"] == expected_arm
    assert cleaned["nested"]["output"] == expected_out

    # Escapes via traversal or external absolute path must raise ValueError
    for key in (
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
    ):
        with pytest.raises(ValueError):
            sanitize_tool_paths({key: "../../etc/passwd"}, proj_dir)
        with pytest.raises(ValueError):
            sanitize_tool_paths({key: "/etc/passwd"}, proj_dir)

    # Extra OpenBone path keys and document (file path vs inline JSON)
    extra = sanitize_tool_paths(
        {
            "saveTrack": "openbone/track.json",
            "atlas": "exports/hero.atlas",
            "document": "openbone/character.obone",
        },
        proj_dir,
    )
    assert extra["saveTrack"] == str((proj_dir / "openbone" / "track.json").resolve())
    assert extra["atlas"] == str((proj_dir / "exports" / "hero.atlas").resolve())
    assert extra["document"] == str((proj_dir / "openbone" / "character.obone").resolve())

    inline_doc = '  {"version": 1, "skeleton": {}}'
    assert sanitize_tool_paths({"document": inline_doc}, proj_dir)["document"] == inline_doc
    with pytest.raises(ValueError):
        sanitize_tool_paths({"document": "../../etc/passwd"}, proj_dir)
    with pytest.raises(ValueError):
        sanitize_tool_paths({"document": "/etc/passwd"}, proj_dir)

    # Nested list/dict escape must also be blocked
    with pytest.raises(ValueError):
        sanitize_tool_paths({"items": [{"path": "../outside.png"}]}, proj_dir)


@pytest.mark.asyncio
async def test_mcp_client_jsonrpc_roundtrip_and_cleanup() -> None:
    cmd = [sys.executable, "-u", "-c", FAKE_MCP_SERVER_CODE]
    client = OpenBoneMcpClient(command=cmd)
    async with client:
        assert client.server_info["name"] == "fake-openbone"
        assert client.server_info["version"] == "0.4.20-test"

        tools = await client.list_tools()
        assert [t["name"] for t in tools] == ["new_project", "add_slot"]

        result = await client.call_tool("new_project", {"name": "Hero"})
        payload = json.loads(result["content"][0]["text"])
        assert payload == {"echo_tool": "new_project", "echo_args": {"name": "Hero"}}
        assert client._proc is not None
        proc = client._proc

    assert proc.returncode is not None


class _FakeOpenBoneClient:
    calls: list[tuple[str, dict[str, Any]]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.init_kwargs = kwargs
        self.server_info = {"name": "openbone", "version": "0.4.20"}

    async def __aenter__(self) -> _FakeOpenBoneClient:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    async def list_tools(self) -> list[dict[str, Any]]:
        return [
            {"name": "new_project", "description": "Start a new empty project"},
            {"name": "add_slot", "description": "[rig] Add a slot"},
            {"name": "auto_weights", "description": "[attachment] Bind mesh to bones"},
            {"name": "render_frame", "description": "Render the artboard to a PNG"},
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = dict(arguments or {})
        self.__class__.calls.append((name, args))

        if name == "new_project":
            if "path" in args:
                Path(args["path"]).parent.mkdir(parents=True, exist_ok=True)
                Path(args["path"]).write_text('{"version":1}', encoding="utf-8")
            body = json.dumps({"ok": True, "rootBone": "root"})
            return {"content": [{"type": "text", "text": body}]}

        if name == "save_project":
            if "path" in args:
                Path(args["path"]).parent.mkdir(parents=True, exist_ok=True)
                Path(args["path"]).write_text('{"version":1}', encoding="utf-8")
            body = json.dumps({"ok": True, "path": args.get("path")})
            return {"content": [{"type": "text", "text": body}]}

        if name == "auto_rig":
            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "ok": True,
                                "bones": [
                                    {"name": "torso", "parent": "root"},
                                    {"name": "hair", "parent": "torso"},
                                ],
                                "ik": ["left_leg_ik"],
                                "parts": [
                                    {"slot": "slot_0", "name": "head"},
                                    {"slot": "slot_1", "name": "torso"},
                                ],
                            }
                        ),
                    }
                ]
            }

        if name == "auto_weights":
            expected = {"slot_0": "head", "slot_1": "torso"}
            slot_id = args.get("slot")
            if slot_id in expected and args.get("attachment") != expected[slot_id]:
                return {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Attachment {args.get('attachment')!r} not found on {slot_id}"
                            ),
                        }
                    ],
                }
            return {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}

        if name == "render_frame":
            return {
                "content": [
                    {
                        "type": "image",
                        "data": base64.b64encode(TINY_PNG).decode("ascii"),
                        "mimeType": "image/png",
                    }
                ]
            }

        if name == "render_gif":
            out = Path(args["out"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"GIF89a\x01\x00\x01\x00\x00\x00\x00;")
            return {"content": [{"type": "text", "text": f"Saved {out}"}]}

        if name == "export_file":
            out = Path(args["out"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"EXPORT_BYTES")
            return {"content": [{"type": "text", "text": f"Saved {out} (0.1 KB)"}]}

        return {"content": [{"type": "text", "text": json.dumps({"ok": True, "tool": name})}]}


def test_openbone_power_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EZY_RIG_WORKSPACE_ROOT", str(tmp_path))
    _FakeOpenBoneClient.calls = []
    monkeypatch.setattr("app.routers.openbone.OpenBoneMcpClient", _FakeOpenBoneClient)

    app = create_app()
    client = TestClient(app)

    # 1. GET /api/openbone/tools
    tools_resp = client.get("/api/openbone/tools")
    assert tools_resp.status_code == 200
    tools_data = tools_resp.json()
    assert tools_data["total_count"] == 4
    assert "rig" in tools_data["groups"]

    # Create a project first
    proj_resp = client.post("/api/projects", json={"name": "Knight", "style": "ghibli_2d"})
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    # 2. POST /openbone/new
    new_resp = client.post(f"/api/projects/{project_id}/openbone/new", json={"name": "KnightRig"})
    assert new_resp.status_code == 200
    assert new_resp.json()["rel_path"] == "openbone/character.obone"
    assert [c[0] for c in _FakeOpenBoneClient.calls[-2:]] == ["new_project", "save_project"]

    # 3. POST /openbone/import-parts
    _FakeOpenBoneClient.calls.clear()
    imp_resp = client.post(
        f"/api/projects/{project_id}/openbone/import-parts",
        files=[("files", ("head.png", TINY_PNG, "image/png"))],
    )
    assert imp_resp.status_code == 200
    assert imp_resp.json()["parts"][0]["name"] == "head"
    assert [c[0] for c in _FakeOpenBoneClient.calls] == [
        "import_image",
        "add_slot",
        "add_region",
        "save_project",
    ]

    # 4. POST /openbone/autorig with trace_mesh, auto_weights, ik, physics
    _FakeOpenBoneClient.calls.clear()
    rig_resp = client.post(
        f"/api/projects/{project_id}/openbone/autorig",
        json={
            "ik": True,
            "trace_mesh": True,
            "auto_weights": True,
            "physics": True,
        },
    )
    assert rig_resp.status_code == 200
    called_names = [c[0] for c in _FakeOpenBoneClient.calls]
    assert "auto_rig" in called_names
    assert "trace_mesh" in called_names
    assert "auto_weights" in called_names
    weight_calls = [args for name, args in _FakeOpenBoneClient.calls if name == "auto_weights"]
    assert any(c["slot"] == "slot_1" and c["attachment"] == "torso" for c in weight_calls)
    assert "add_physics_constraint" in called_names
    assert called_names[-1] == "save_project"

    # 5. POST /openbone/render (frame PNG + gif)
    frame_resp = client.post(
        f"/api/projects/{project_id}/openbone/render",
        json={"mode": "frame", "show_bones": True},
    )
    assert frame_resp.status_code == 200
    frame_data = frame_resp.json()
    assert frame_data["mime_type"] == "image/png"
    assert frame_data["rel_path"].startswith("openbone/renders/")
    assert frame_data["rel_path"].endswith(".png")
    dl_png = client.get(frame_data["preview_url"])
    assert dl_png.status_code == 200
    assert dl_png.content == TINY_PNG

    gif_resp = client.post(
        f"/api/projects/{project_id}/openbone/render",
        json={"mode": "gif", "animation": "idle", "fps": 12, "duration": 1.5},
    )
    assert gif_resp.status_code == 200
    gif_data = gif_resp.json()
    assert gif_data["mime_type"] == "image/gif"
    assert gif_data["rel_path"].endswith(".gif")

    # 6. POST /openbone/export-godot (spritesheet, obone, obonb)
    _FakeOpenBoneClient.calls.clear()
    exp_sheet = client.post(
        f"/api/projects/{project_id}/openbone/export-godot",
        json={"mode": "spritesheet"},
    )
    assert exp_sheet.status_code == 200
    sheet_data = exp_sheet.json()
    assert sheet_data["rel_path"].startswith("exports/")
    assert sheet_data["rel_path"].endswith(".zip")
    assert sheet_data["size_bytes"] == len(b"EXPORT_BYTES")
    assert _FakeOpenBoneClient.calls[-1][0] == "export_file"
    assert _FakeOpenBoneClient.calls[-1][1]["format"] == "spritesheet"
    assert _FakeOpenBoneClient.calls[-1][1]["engine"] == "godot"
    assert _FakeOpenBoneClient.calls[-1][1]["transparent"] is True

    exp_obone = client.post(
        f"/api/projects/{project_id}/openbone/export-godot",
        json={"mode": "obone"},
    )
    assert exp_obone.status_code == 200
    assert exp_obone.json()["rel_path"].endswith(".obone")
    assert _FakeOpenBoneClient.calls[-1][1]["format"] == "obone"
    assert _FakeOpenBoneClient.calls[-1][1]["embed"] is True

    exp_obonb = client.post(
        f"/api/projects/{project_id}/openbone/export-godot",
        json={"mode": "obonb"},
    )
    assert exp_obonb.status_code == 200
    assert exp_obonb.json()["rel_path"].endswith(".obonb")
    assert _FakeOpenBoneClient.calls[-1][1]["format"] == "obonb"
    assert _FakeOpenBoneClient.calls[-1][1]["pack"] is True

    # 7. POST /openbone/call-tool (safe succeeds, escape returns 400)
    safe_call = client.post(
        f"/api/projects/{project_id}/openbone/call-tool",
        json={"tool": "get_summary", "arguments": {}},
    )
    assert safe_call.status_code == 200
    assert safe_call.json()["ok"] is True

    escape_call = client.post(
        f"/api/projects/{project_id}/openbone/call-tool",
        json={"tool": "import_image", "arguments": {"path": "../../etc/passwd"}},
    )
    assert escape_call.status_code == 400


@pytest.mark.asyncio
async def test_mcp_client_wraps_oserror_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Missing binary -> OSError wrapped in OpenBoneMcpError
    bad_client = OpenBoneMcpClient(command=["definitely-nonexistent-openbone-bin-xyz"])
    with pytest.raises(OpenBoneMcpError, match="Failed to launch OpenBone MCP"):
        async with bad_client:
            pass

    # 2. Hanging server -> TimeoutError wrapped in OpenBoneMcpError
    hang_cmd = [sys.executable, "-u", "-c", "import time; time.sleep(10)"]
    slow_client = OpenBoneMcpClient(command=hang_cmd, timeout=0.1)
    with pytest.raises(OpenBoneMcpError, match="timed out"):
        async with slow_client:
            pass
    assert slow_client._proc is None

    # 3. Router maps OpenBoneMcpError (e.g. from missing binary) to HTTP 502
    def _failing_client(*args: Any, **kwargs: Any) -> OpenBoneMcpClient:
        return OpenBoneMcpClient(command=["definitely-nonexistent-openbone-bin-xyz"])

    monkeypatch.setattr("app.routers.openbone.OpenBoneMcpClient", _failing_client)
    api = TestClient(create_app())
    resp = api.get("/api/openbone/tools")
    assert resp.status_code == 502
