from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import ProjectMeta, RefItem
from app.services.agy_orchestrator import (
    build_agy_command,
    build_orchestrator_prompt,
    parse_agy_stream_line,
)


def _parse_sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    current_event: str | None = None
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            current_event = None
            continue
        if line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and current_event is not None:
            payload = json.loads(line.split(":", 1)[1].strip())
            events.append((current_event, payload))
    return events


class _FakeStdout:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = list(lines)

    async def readline(self) -> bytes:
        if not self._lines:
            return b""
        return self._lines.pop(0)


class _FakeStderr:
    def __init__(self, content: bytes = b"") -> None:
        self._content = content

    async def read(self) -> bytes:
        return self._content


class _FakeProc:
    def __init__(
        self,
        lines: list[bytes],
        *,
        returncode: int = 0,
        stderr: bytes = b"",
    ) -> None:
        self.stdout = _FakeStdout(lines)
        self.stderr = _FakeStderr(stderr)
        self._final_rc = returncode
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False

    def terminate(self) -> None:
        self.terminated = True
        self._final_rc = -15
        self.returncode = -15

    def kill(self) -> None:
        self.killed = True
        self._final_rc = -9
        self.returncode = -9

    async def wait(self) -> int:
        self.returncode = self._final_rc
        return self._final_rc


def test_build_agy_command_ordering_and_attached_prompt(tmp_path: Path) -> None:
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    prompt = "-สร้างสไปรต์ชีตตัวละครอัศวิน 16-bit พร้อม --state idle"

    cmd = build_agy_command(
        agy_bin="/Users/mbkkprajukk/.local/bin/agy",
        model="gemini-4-neon-medium",
        project_dir=proj_dir,
        prompt=prompt,
    )

    assert cmd[0] == "/Users/mbkkprajukk/.local/bin/agy"
    assert "--dangerously-skip-permissions" in cmd
    assert "--output-format" in cmd
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert "--model" in cmd
    assert cmd[cmd.index("--model") + 1] == "gemini-4-neon-medium"
    assert "--add-dir" in cmd
    assert cmd[cmd.index("--add-dir") + 1] == str(proj_dir)
    assert "--resume" not in cmd

    # Prompt MUST be attached as -p=<prompt>, never ["-p", prompt]
    assert "-p" not in cmd
    prompt_args = [arg for arg in cmd if arg.startswith("-p=")]
    assert len(prompt_args) == 1
    assert prompt_args[0] == f"-p={prompt}"

    # --dangerously-skip-permissions MUST appear BEFORE -p=<prompt>
    skip_idx = cmd.index("--dangerously-skip-permissions")
    prompt_idx = cmd.index(prompt_args[0])
    assert skip_idx < prompt_idx

    # With optional --resume
    cmd_resume = build_agy_command(
        agy_bin="/Users/mbkkprajukk/.local/bin/agy",
        model="gemini-4-neon-medium",
        project_dir=proj_dir,
        prompt=prompt,
        resume_id="conv-abc-123",
    )
    assert "--resume" in cmd_resume
    assert cmd_resume[cmd_resume.index("--resume") + 1] == "conv-abc-123"
    assert cmd_resume.index("--dangerously-skip-permissions") < cmd_resume.index(f"-p={prompt}")

    # Reject flag-like resume_id
    with pytest.raises(ValueError):
        build_agy_command(
            agy_bin="/Users/mbkkprajukk/.local/bin/agy",
            model="gemini-4-neon-medium",
            project_dir=proj_dir,
            prompt="hello",
            resume_id="--evil-flag",
        )


def test_build_orchestrator_prompt_includes_engines_and_blueprint(tmp_path: Path) -> None:
    proj_dir = tmp_path / "hero-proj"
    (proj_dir / "refs").mkdir(parents=True)
    meta = ProjectMeta(
        id="hero-proj",
        name="อัศวินน้อย",
        style="pixel_art",
        created_at="2026-12-13T10:00:00Z",
        master_blueprint="refs/blueprint.png",
    )
    refs = [
        RefItem(
            filename="blueprint.png",
            rel_path="refs/blueprint.png",
            url="/api/projects/hero-proj/files/refs/blueprint.png",
            size_bytes=1024,
            is_master_blueprint=True,
        ),
        RefItem(
            filename="sword.png",
            rel_path="refs/sword.png",
            url="/api/projects/hero-proj/files/refs/sword.png",
            size_bytes=512,
            is_master_blueprint=False,
        ),
    ]

    prompt = build_orchestrator_prompt(
        project_meta=meta,
        project_dir=proj_dir,
        refs=refs,
        user_message="ช่วยสร้างสไปรต์ชีตและริกตัวละครให้หน่อย",
        attached_refs=["refs/sword.png"],
    )

    assert "master_blueprint" in prompt
    assert "refs/blueprint.png" in prompt
    assert "refs/sword.png" in prompt
    assert "sprite-gen" in prompt
    assert "--provider antigravity" in prompt
    assert "OpenBone" in prompt
    assert "render_frame" in prompt
    assert "render_gif" in prompt
    assert "ช่วยสร้างสไปรต์ชีตและริกตัวละครให้หน่อย" in prompt


def test_parse_agy_stream_line_normalizes_events() -> None:
    # system/init -> session_init
    init_line = json.dumps(
        {
            "type": "system",
            "subtype": "init",
            "session_id": "sess-001",
            "model": "gemini-4-neon-medium",
        }
    )
    init_events = parse_agy_stream_line(init_line)
    assert len(init_events) == 1
    assert init_events[0]["event"] == "session_init"
    assert init_events[0]["data"]["session_id"] == "sess-001"

    # assistant text + tool_use blocks -> assistant_delta + tool_status
    assistant_line = json.dumps(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "text", "text": "กำลังเริ่มสร้างสไปรต์ชีตครับ"},
                    {
                        "type": "tool_use",
                        "id": "tu_1",
                        "name": "render_gif",
                        "input": {"animation": "walk"},
                    },
                ]
            },
        }
    )
    assistant_events = parse_agy_stream_line(assistant_line)
    assert [e["event"] for e in assistant_events] == ["assistant_delta", "tool_status"]
    assert assistant_events[0]["data"]["text"] == "กำลังเริ่มสร้างสไปรต์ชีตครับ"
    assert assistant_events[1]["data"]["tool"] == "render_gif"
    assert assistant_events[1]["data"]["status"] == "running"

    # content_block_delta -> assistant_delta
    delta_line = json.dumps(
        {
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": "สวัสดี"},
        }
    )
    delta_events = parse_agy_stream_line(delta_line)
    assert len(delta_events) == 1
    assert delta_events[0]["event"] == "assistant_delta"
    assert delta_events[0]["data"]["text"] == "สวัสดี"

    # tool_result -> tool_status completed
    tool_res_line = json.dumps(
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu_1",
                        "is_error": False,
                    }
                ]
            },
        }
    )
    res_events = parse_agy_stream_line(tool_res_line)
    assert len(res_events) == 1
    assert res_events[0]["event"] == "tool_status"
    assert res_events[0]["data"]["status"] == "completed"

    # result -> done
    done_line = json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "session_id": "sess-001",
            "result": "เสร็จเรียบร้อย",
            "duration_ms": 1200,
        }
    )
    done_events = parse_agy_stream_line(done_line)
    assert len(done_events) == 1
    assert done_events[0]["event"] == "done"
    assert done_events[0]["data"]["ok"] is True
    assert done_events[0]["data"]["session_id"] == "sess-001"

    # non-json / empty -> []
    assert parse_agy_stream_line("") == []
    assert parse_agy_stream_line("not valid json") == []


def test_orchestrator_chat_sse_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EZY_RIG_WORKSPACE_ROOT", str(tmp_path))
    app = create_app()
    client = TestClient(app)

    create_resp = client.post("/api/projects", json={"name": "Hero", "style": "pixel_art"})
    assert create_resp.status_code == 201
    project_id = create_resp.json()["id"]
    proj_dir = tmp_path / "projects" / project_id

    stream_lines = [
        (
            json.dumps(
                {
                    "type": "system",
                    "subtype": "init",
                    "session_id": "conv-999",
                    "model": "gemini-4-neon-medium",
                }
            )
            + "\n"
        ).encode(),
        (
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {"type": "text", "text": "กำลังเรนเดอร์ภาพตัวอย่าง..."},
                            {
                                "type": "tool_use",
                                "id": "tu-render",
                                "name": "render_gif",
                                "input": {},
                            },
                        ]
                    },
                }
            )
            + "\n"
        ).encode(),
        (
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "session_id": "conv-999",
                    "result": "เรียบร้อย",
                }
            )
            + "\n"
        ).encode(),
    ]

    captured_cmd: list[str] = []

    async def _fake_exec(*cmd: str, **kwargs: Any) -> _FakeProc:
        captured_cmd.extend(cmd)
        # Simulate agy creating a rendered GIF artifact during the run
        renders_dir = proj_dir / "openbone" / "renders"
        renders_dir.mkdir(parents=True, exist_ok=True)
        (renders_dir / "walk.gif").write_bytes(b"GIF89a")
        return _FakeProc(stream_lines, returncode=0)

    with patch(
        "app.services.agy_orchestrator.asyncio.create_subprocess_exec",
        new=AsyncMock(side_effect=_fake_exec),
    ):
        resp = client.post(
            f"/api/projects/{project_id}/orchestrator/chat",
            json={"message": "ช่วยเรนเดอร์ท่าเดินให้หน่อย"},
        )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers.get("X-Job-Id", "").startswith("agy-")

    # Verify CLI invocation safety
    assert "--dangerously-skip-permissions" in captured_cmd
    prompt_arg = next(a for a in captured_cmd if a.startswith("-p="))
    assert captured_cmd.index("--dangerously-skip-permissions") < captured_cmd.index(prompt_arg)

    events = _parse_sse_events(resp.text)
    event_names = [name for name, _ in events]
    assert "session_init" in event_names
    assert "assistant_delta" in event_names
    assert "tool_status" in event_names
    assert "artifact_preview" in event_names
    assert "done" in event_names

    # Artifact preview points to safe project files URL
    artifact_data = next(data for name, data in events if name == "artifact_preview")
    assert artifact_data["rel_path"] == "openbone/renders/walk.gif"
    assert artifact_data["url"] == f"/api/projects/{project_id}/files/openbone/renders/walk.gif"
    assert artifact_data["kind"] == "gif"

    # JobRegistry is cleaned up after stream completes
    assert len(app.state.job_registry._jobs) == 0


def test_orchestrator_chat_rejects_traversal_and_emits_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EZY_RIG_WORKSPACE_ROOT", str(tmp_path))
    app = create_app()
    client = TestClient(app)

    create_resp = client.post("/api/projects", json={"name": "Hero2", "style": "ghibli_2d"})
    project_id = create_resp.json()["id"]

    # Path traversal in attached_refs -> HTTP 400
    bad_resp = client.post(
        f"/api/projects/{project_id}/orchestrator/chat",
        json={"message": "hello", "attached_refs": ["../../etc/passwd"]},
    )
    assert bad_resp.status_code == 400

    # Cancelled subprocess (negative return code) -> emits cancelled event
    async def _fake_cancelled_exec(*cmd: str, **kwargs: Any) -> _FakeProc:
        return _FakeProc([], returncode=-15)

    with patch(
        "app.services.agy_orchestrator.asyncio.create_subprocess_exec",
        new=AsyncMock(side_effect=_fake_cancelled_exec),
    ):
        cancel_resp = client.post(
            f"/api/projects/{project_id}/orchestrator/chat",
            json={"message": "cancel me"},
        )

    assert cancel_resp.status_code == 200
    events = _parse_sse_events(cancel_resp.text)
    assert any(name == "cancelled" for name, _ in events)
    assert len(app.state.job_registry._jobs) == 0


@pytest.mark.asyncio
async def test_stream_agy_chat_reaps_subprocess_on_disconnect(tmp_path: Path) -> None:
    from app.services.agy_orchestrator import stream_agy_chat
    from app.services.job_registry import JobRegistry

    class _SlowStdout:
        async def readline(self) -> bytes:
            await asyncio.sleep(10)
            return b""

    proc = _FakeProc([], returncode=0)
    proc.stdout = _SlowStdout()  # type: ignore[assignment]
    registry = JobRegistry()

    with patch(
        "app.services.agy_orchestrator.asyncio.create_subprocess_exec",
        new=AsyncMock(return_value=proc),
    ):
        gen = stream_agy_chat(
            project_id="hero-1",
            project_dir=tmp_path,
            cmd=["agy", "--dangerously-skip-permissions", "-p=hi"],
            job_id="agy-test1",
            registry=registry,
        )
        task = asyncio.create_task(gen.__anext__())
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await gen.aclose()

    assert proc.terminated is True
    assert len(registry._jobs) == 0


@pytest.mark.asyncio
async def test_stream_agy_chat_passes_4mib_limit_and_wraps_oserror(
    tmp_path: Path,
) -> None:
    from app.services.agy_orchestrator import stream_agy_chat
    from app.services.job_registry import JobRegistry

    registry = JobRegistry()
    captured_kwargs: dict[str, Any] = {}

    async def _fake_exec_oserror(*cmd: str, **kwargs: Any) -> _FakeProc:
        captured_kwargs.update(kwargs)
        raise FileNotFoundError("No such file or directory: '/missing/agy'")

    with patch(
        "app.services.agy_orchestrator.asyncio.create_subprocess_exec",
        new=AsyncMock(side_effect=_fake_exec_oserror),
    ):
        frames = [
            frame
            async for frame in stream_agy_chat(
                project_id="hero-1",
                project_dir=tmp_path,
                cmd=["/missing/agy", "--dangerously-skip-permissions", "-p=hi"],
                job_id="agy-oserr",
                registry=registry,
            )
        ]

    assert captured_kwargs.get("limit") == 4 * 1024 * 1024
    events = _parse_sse_events("".join(frames))
    assert len(events) == 1
    assert events[0][0] == "error"
    assert events[0][1]["ok"] is False
    assert events[0][1]["job_id"] == "agy-oserr"
    assert "/missing/agy" in events[0][1]["detail"]
    assert len(registry._jobs) == 0


@pytest.mark.asyncio
async def test_stream_agy_chat_reaps_proc_on_generator_close_and_error(
    tmp_path: Path,
) -> None:
    from app.services.agy_orchestrator import stream_agy_chat
    from app.services.job_registry import JobRegistry

    class _BlockingStderr:
        def __init__(self) -> None:
            self.cancelled = False

        async def read(self) -> bytes:
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                self.cancelled = True
                raise
            return b""

    # Case 1: GeneratorExit via aclose() mid-stream
    init_bytes = (
        json.dumps({"type": "system", "subtype": "init", "session_id": "s1"}) + "\n"
    ).encode()
    proc1 = _FakeProc([init_bytes], returncode=0)
    stderr1 = _BlockingStderr()
    proc1.stderr = stderr1  # type: ignore[assignment]
    registry = JobRegistry()

    with patch(
        "app.services.agy_orchestrator.asyncio.create_subprocess_exec",
        new=AsyncMock(return_value=proc1),
    ):
        gen = stream_agy_chat(
            project_id="hero-1",
            project_dir=tmp_path,
            cmd=["agy", "--dangerously-skip-permissions", "-p=hi"],
            job_id="agy-close",
            registry=registry,
        )
        first_frame = await gen.__anext__()
        assert "session_init" in first_frame
        await asyncio.sleep(0)
        await gen.aclose()

    assert proc1.terminated is True
    assert stderr1.cancelled is True
    assert len(registry._jobs) == 0

    # Case 2: Unexpected exception during stdout.readline()
    class _ExplodingStdout:
        async def readline(self) -> bytes:
            await asyncio.sleep(0)
            raise RuntimeError("boom")

    proc2 = _FakeProc([], returncode=0)
    stderr2 = _BlockingStderr()
    proc2.stdout = _ExplodingStdout()  # type: ignore[assignment]
    proc2.stderr = stderr2  # type: ignore[assignment]

    with patch(
        "app.services.agy_orchestrator.asyncio.create_subprocess_exec",
        new=AsyncMock(return_value=proc2),
    ):
        gen2 = stream_agy_chat(
            project_id="hero-1",
            project_dir=tmp_path,
            cmd=["agy", "--dangerously-skip-permissions", "-p=hi"],
            job_id="agy-boom",
            registry=registry,
        )
        with pytest.raises(RuntimeError, match="boom"):
            await gen2.__anext__()

    assert proc2.terminated is True
    assert stderr2.cancelled is True
    assert len(registry._jobs) == 0


def test_parse_agy_v1_native_stream_json() -> None:
    init_evs = parse_agy_stream_line(
        json.dumps(
            {
                "event": "init",
                "conversation_id": "conv-123",
                "init": {"model": "gemini-4-neon-medium", "cwd": "/tmp"},
            }
        )
    )
    assert init_evs == [
        {
            "event": "session_init",
            "data": {
                "session_id": "conv-123",
                "conversation_id": "conv-123",
                "model": "gemini-4-neon-medium",
                "cwd": "/tmp",
            },
        }
    ]
    delta_evs = parse_agy_stream_line(
        json.dumps(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-123",
                    "step_index": 1,
                    "state": "ACTIVE",
                    "step_type": "agent_response",
                    "text_delta": "สวัสดี",
                },
            }
        )
    )
    assert delta_evs == [{"event": "assistant_delta", "data": {"text": "สวัสดี"}}]
    done_evs = parse_agy_stream_line(
        json.dumps(
            {
                "event": "result",
                "result": {
                    "conversation_id": "conv-123",
                    "status": "SUCCESS",
                    "response": "สวัสดี\n",
                    "duration_seconds": 1.25,
                },
            }
        )
    )
    assert done_evs[0]["event"] == "done"
    assert done_evs[0]["data"]["conversation_id"] == "conv-123"
    assert done_evs[0]["data"]["duration_ms"] == 1250
