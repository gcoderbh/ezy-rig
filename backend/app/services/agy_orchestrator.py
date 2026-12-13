from __future__ import annotations

import asyncio
import contextlib
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from app.models import ProjectMeta, RefItem
from app.security import assert_within
from app.services.job_registry import JobRegistry

_ARTIFACT_SUBDIRS = (
    "openbone/renders",
    "openbone/exports",
    "renders",
    "exports",
    "spritegen",
)
_STREAM_LIMIT_BYTES = 4 * 1024 * 1024
_MEDIA_EXTS = {".png", ".gif", ".webp", ".jpg", ".jpeg"}
_MENTIONED_PATH_RE = re.compile(
    r"(?:^|[\s\"'`(])([A-Za-z0-9_./-]+\.(?:png|gif|webp|jpg|jpeg))(?=[\s\"'`),;:]|$)",
    re.IGNORECASE,
)


def _format_sse(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def _validate_cli_token(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty")
    if cleaned.startswith("-") or any(ch in cleaned for ch in ("\n", "\r", "\x00")):
        raise ValueError(f"Invalid {field_name}: '{value}'")
    return cleaned


def build_agy_command(
    agy_bin: str,
    model: str,
    project_dir: Path | str,
    prompt: str,
    resume_id: str | None = None,
) -> list[str]:
    """Build sanitized `agy` CLI command array (`shell=False`).

    Always places `--dangerously-skip-permissions` BEFORE `-p=<prompt>`, and
    always attaches the prompt as `-p=<prompt>` so leading `-` or Thai text is
    never misinterpreted as a CLI flag.
    """
    clean_model = _validate_cli_token(model, "model")
    cmd = [
        agy_bin,
        "--dangerously-skip-permissions",
        "--output-format",
        "stream-json",
        "--model",
        clean_model,
        "--add-dir",
        str(project_dir),
    ]
    if resume_id:
        clean_resume = _validate_cli_token(resume_id, "resume_id")
        cmd.extend(["--resume", clean_resume])
    cmd.append(f"-p={prompt}")
    return cmd


def build_orchestrator_prompt(
    project_meta: ProjectMeta,
    project_dir: Path,
    refs: list[RefItem],
    user_message: str,
    attached_refs: list[str] | None = None,
) -> str:
    """Assemble Thai-primary studio orchestrator prompt with project & engine context."""
    attached_set = set(attached_refs or [])
    blueprint_rel = project_meta.master_blueprint
    if blueprint_rel:
        blueprint_line = f"{blueprint_rel} ({(project_dir / blueprint_rel).resolve()})"
    else:
        blueprint_line = "(ยังไม่ได้ตั้งค่า master_blueprint)"

    ref_lines: list[str] = []
    for item in refs:
        tags: list[str] = []
        if item.is_master_blueprint:
            tags.append("master_blueprint")
        if item.rel_path in attached_set:
            tags.append("attached")
        tag_str = f" [{', '.join(tags)}]" if tags else ""
        ref_lines.append(f"- {item.rel_path}{tag_str}")
    for rel in attached_refs or []:
        if not any(r.rel_path == rel for r in refs):
            ref_lines.append(f"- {rel} [attached]")
    refs_section = "\n".join(ref_lines) if ref_lines else "- (ไม่มีภาพอ้างอิง)"

    return (
        "คุณคือ AI Studio Orchestrator ของ Ezy-Rig v2 "
        "ตอบเป็นภาษาไทยที่กระชับ ชัดเจน โดยคงศัพท์เทคนิคมาตรฐาน "
        "(OpenBone, MCP, Weighted Mesh, IK, Physics, State Machine, "
        "Godot .tres/.tscn, pixel_unfake, Decontam)\n\n"
        "## ข้อมูลโปรเจกต์ปัจจุบัน\n"
        f"- Project ID: {project_meta.id}\n"
        f"- ชื่อโปรเจกต์: {project_meta.name}\n"
        f"- สไตล์: {project_meta.style}\n"
        f"- โฟลเดอร์โปรเจกต์: {project_dir.resolve()}\n"
        f"- master_blueprint: {blueprint_line}\n"
        f"- โฟลเดอร์งาน: refs/, spritegen/, openbone/, openbone/renders/, exports/\n\n"
        "## ภาพอ้างอิงในโปรเจกต์ (References)\n"
        f"{refs_section}\n\n"
        "## เครื่องมือที่ใช้งานได้\n"
        "1. `sprite-gen` CLI (`python -m sprite_gen.cli`): "
        "ใช้ `prepare` (รองรับ `--fit-pixel-unfake` สำหรับ pixel_art), "
        "`gen` / `gen-set` ด้วย `--provider antigravity`, "
        "`extract` (`--decontam auto`), และ `compose-atlas` "
        "เพื่อสร้างสไปรต์ชีตและส่งออก Godot 4 `.tres`/`.tscn`\n"
        "2. OpenBone MCP tools: "
        "`new_project`, `save_project`, `import_image`, `process_image`, "
        "`auto_rig`, `trace_mesh`, `auto_weights`, `add_ik_constraint`, "
        "`add_physics_constraint`, `create_state_machine`, `export_file` "
        "(Godot 4 spritesheet `.tres`/`.tscn` หรือ `.obone`/`.obonb`)\n"
        "3. Visual Self-Check: หลังแก้ไขริกหรือแอนิเมชันใน OpenBone "
        "ให้ตรวจสอบผลลัพธ์ด้วย `render_frame` หรือ `render_gif` "
        "และบันทึกภาพ/GIF ไว้ใน `openbone/renders/` เพื่อให้ผู้ใช้ดูพรีวิวได้ทันที\n\n"
        "## คำสั่งจากผู้ใช้\n"
        f"{user_message.strip()}"
    )


def _normalize_event_obj(obj: dict[str, Any]) -> list[dict[str, Any]]:
    event_type = obj.get("type")
    if event_type == "stream_event" and isinstance(obj.get("event"), dict):
        return _normalize_event_obj(obj["event"])

    if event_type in ("system", "init"):
        subtype = obj.get("subtype")
        session_id = obj.get("session_id") or obj.get("conversation_id")
        if event_type == "init" or subtype == "init" or session_id:
            return [
                {
                    "event": "session_init",
                    "data": {
                        "session_id": session_id,
                        "model": obj.get("model"),
                        "cwd": obj.get("cwd"),
                    },
                }
            ]
        return []

    if event_type == "assistant":
        events: list[dict[str, Any]] = []
        message = obj.get("message")
        content = message.get("content") if isinstance(message, dict) else obj.get("content")
        if isinstance(content, str) and content:
            events.append({"event": "assistant_delta", "data": {"text": content}})
        elif isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text" and block.get("text"):
                    events.append(
                        {"event": "assistant_delta", "data": {"text": str(block["text"])}}
                    )
                elif btype == "tool_use":
                    events.append(
                        {
                            "event": "tool_status",
                            "data": {
                                "tool": str(block.get("name", "unknown")),
                                "tool_use_id": block.get("id"),
                                "status": "running",
                                "input": block.get("input", {}),
                            },
                        }
                    )
        return events

    if event_type == "content_block_delta":
        delta = obj.get("delta")
        if isinstance(delta, dict):
            text = delta.get("text")
            if delta.get("type") == "text_delta" and text:
                return [{"event": "assistant_delta", "data": {"text": str(text)}}]
        return []

    if event_type in ("text", "assistant_delta") and obj.get("text"):
        return [{"event": "assistant_delta", "data": {"text": str(obj["text"])}}]

    if event_type == "tool_use":
        return [
            {
                "event": "tool_status",
                "data": {
                    "tool": str(obj.get("name") or obj.get("tool") or "unknown"),
                    "tool_use_id": obj.get("id") or obj.get("tool_use_id"),
                    "status": "running",
                    "input": obj.get("input", {}),
                },
            }
        ]

    if event_type == "tool_result":
        is_err = bool(obj.get("is_error"))
        return [
            {
                "event": "tool_status",
                "data": {
                    "tool": str(obj.get("name") or obj.get("tool") or "tool"),
                    "tool_use_id": obj.get("tool_use_id") or obj.get("id"),
                    "status": "error" if is_err else "completed",
                    "is_error": is_err,
                },
            }
        ]

    if event_type == "user":
        events = []
        message = obj.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    is_err = bool(block.get("is_error"))
                    events.append(
                        {
                            "event": "tool_status",
                            "data": {
                                "tool": str(block.get("name") or "tool"),
                                "tool_use_id": block.get("tool_use_id"),
                                "status": "error" if is_err else "completed",
                                "is_error": is_err,
                            },
                        }
                    )
        return events

    if event_type == "result":
        session_id = obj.get("session_id") or obj.get("conversation_id")
        if obj.get("is_error") or obj.get("subtype") == "error":
            detail = obj.get("result") or obj.get("error") or "Orchestrator returned an error"
            return [
                {
                    "event": "error",
                    "data": {
                        "ok": False,
                        "detail": str(detail),
                        "session_id": session_id,
                    },
                }
            ]
        return [
            {
                "event": "done",
                "data": {
                    "ok": True,
                    "result": obj.get("result"),
                    "session_id": session_id,
                    "duration_ms": obj.get("duration_ms"),
                    "cost_usd": obj.get("total_cost_usd") or obj.get("cost_usd"),
                },
            }
        ]

    if event_type == "error":
        detail = obj.get("error") or obj.get("message") or "Unknown orchestrator error"
        return [{"event": "error", "data": {"ok": False, "detail": str(detail)}}]

    return []


def parse_agy_stream_line(line: str) -> list[dict[str, Any]]:
    """Parse one stdout NDJSON line from `agy --output-format stream-json`."""
    stripped = line.strip()
    if not stripped:
        return []
    try:
        obj = json.loads(stripped)
    except json.JSONDecodeError:
        return []
    if not isinstance(obj, dict):
        return []
    return _normalize_event_obj(obj)


def _snapshot_artifacts(project_dir: Path) -> dict[str, int]:
    snapshot: dict[str, int] = {}
    resolved_proj = project_dir.resolve()
    for subdir in _ARTIFACT_SUBDIRS:
        base = resolved_proj / subdir
        if not base.is_dir():
            continue
        for entry in base.rglob("*"):
            if entry.is_file() and entry.suffix.lower() in _MEDIA_EXTS:
                try:
                    rel = entry.resolve().relative_to(resolved_proj).as_posix()
                    snapshot[rel] = entry.stat().st_mtime_ns
                except (OSError, ValueError):
                    continue
    return snapshot


def _artifact_payload(project_id: str, rel_path: str) -> dict[str, Any]:
    path = Path(rel_path)
    kind = "gif" if path.suffix.lower() == ".gif" else "image"
    return {
        "filename": path.name,
        "rel_path": rel_path,
        "url": f"/api/projects/{project_id}/files/{rel_path}",
        "kind": kind,
    }


def _collect_new_artifacts(
    project_id: str,
    project_dir: Path,
    baseline: dict[str, int],
    emitted: set[str],
    mentioned_paths: set[str],
) -> list[dict[str, Any]]:
    resolved_proj = project_dir.resolve()
    current = _snapshot_artifacts(resolved_proj)
    discovered: list[dict[str, Any]] = []

    for rel_path, mtime_ns in sorted(current.items()):
        if rel_path in emitted:
            continue
        if rel_path not in baseline or mtime_ns > baseline[rel_path]:
            emitted.add(rel_path)
            discovered.append(_artifact_payload(project_id, rel_path))

    for raw_candidate in sorted(mentioned_paths):
        candidate_path = Path(raw_candidate)
        if not candidate_path.is_absolute():
            candidate_path = resolved_proj / candidate_path
        try:
            checked = assert_within(resolved_proj, candidate_path)
        except ValueError:
            continue
        if not checked.is_file() or checked.suffix.lower() not in _MEDIA_EXTS:
            continue
        rel_path = checked.relative_to(resolved_proj).as_posix()
        if rel_path not in emitted:
            emitted.add(rel_path)
            discovered.append(_artifact_payload(project_id, rel_path))

    return discovered


async def _terminate_proc(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        proc.terminate()
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(proc.wait(), timeout=3.0)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()


async def stream_agy_chat(
    *,
    project_id: str,
    project_dir: Path,
    cmd: list[str],
    job_id: str,
    registry: JobRegistry,
) -> AsyncIterator[str]:
    """Run `agy` via exec (`shell=False`) and stream normalized SSE frames."""
    baseline = _snapshot_artifacts(project_dir)
    emitted_artifacts: set[str] = set()
    mentioned_paths: set[str] = set()

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(project_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=_STREAM_LIMIT_BYTES,
        )
    except OSError as exc:
        yield _format_sse(
            "error",
            {
                "job_id": job_id,
                "ok": False,
                "detail": f"Failed to start agy CLI: {exc}",
            },
        )
        return
    registry.register(job_id, proc)
    stderr_task: asyncio.Task[bytes] | None = (
        asyncio.create_task(proc.stderr.read()) if proc.stderr is not None else None
    )

    emitted_terminal = False
    try:
        assert proc.stdout is not None
        while True:
            raw_line = await proc.stdout.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
            for match in _MENTIONED_PATH_RE.findall(line):
                mentioned_paths.add(match)

            for ev in parse_agy_stream_line(line):
                ev_name = ev["event"]
                ev_data = dict(ev["data"])
                ev_data.setdefault("job_id", job_id)

                if ev_name == "done":
                    for art in _collect_new_artifacts(
                        project_id, project_dir, baseline, emitted_artifacts, mentioned_paths
                    ):
                        yield _format_sse("artifact_preview", art)
                    emitted_terminal = True
                    yield _format_sse("done", ev_data)
                elif ev_name == "error":
                    emitted_terminal = True
                    yield _format_sse("error", ev_data)
                else:
                    yield _format_sse(ev_name, ev_data)
                    if ev_name == "tool_status" and ev_data.get("status") == "completed":
                        for art in _collect_new_artifacts(
                            project_id, project_dir, baseline, emitted_artifacts, mentioned_paths
                        ):
                            yield _format_sse("artifact_preview", art)

        exit_code = await proc.wait()
        stderr_text = ""
        if stderr_task is not None:
            stderr_bytes = await stderr_task
            stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()

        if exit_code < 0:
            if not emitted_terminal:
                yield _format_sse(
                    "cancelled",
                    {"job_id": job_id, "exit_code": exit_code, "ok": False},
                )
        elif exit_code != 0:
            if not emitted_terminal:
                detail = stderr_text[:500] if stderr_text else f"agy exited with code {exit_code}"
                yield _format_sse(
                    "error",
                    {
                        "job_id": job_id,
                        "exit_code": exit_code,
                        "ok": False,
                        "detail": detail,
                    },
                )
        elif not emitted_terminal:
            for art in _collect_new_artifacts(
                project_id, project_dir, baseline, emitted_artifacts, mentioned_paths
            ):
                yield _format_sse("artifact_preview", art)
            yield _format_sse("done", {"job_id": job_id, "ok": True, "exit_code": 0})
    finally:
        if proc.returncode is None:
            await _terminate_proc(proc)
        if stderr_task is not None:
            if not stderr_task.done():
                stderr_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await stderr_task
        registry.unregister(job_id)
