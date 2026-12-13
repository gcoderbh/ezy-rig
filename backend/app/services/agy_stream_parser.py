"""NDJSON stream parser for `agy --output-format stream-json`."""

from __future__ import annotations

import json
from typing import Any


def _normalize_agy_v1_event(obj: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize agy CLI native `{"event": "init"|"step_update"|"result"|"error", ...}` lines."""
    ev = obj.get("event")
    if ev == "init":
        info = obj.get("init") if isinstance(obj.get("init"), dict) else {}
        sid = obj.get("conversation_id") or obj.get("session_id") or info.get("conversation_id")
        return [
            {
                "event": "session_init",
                "data": {
                    "session_id": sid,
                    "conversation_id": sid,
                    "model": info.get("model"),
                    "cwd": info.get("cwd"),
                },
            }
        ]
    if ev == "step_update":
        su = obj.get("step_update") if isinstance(obj.get("step_update"), dict) else {}
        stype = str(su.get("step_type") or "")
        delta = su.get("text_delta")
        if stype == "agent_response" and isinstance(delta, str) and delta:
            return [{"event": "assistant_delta", "data": {"text": delta}}]
        if stype and stype not in ("user_input", "agent_response", "thinking"):
            state = str(su.get("state") or "").upper()
            status = (
                "error"
                if state in ("ERROR", "FAILED")
                else ("completed" if state == "DONE" else "running")
            )
            tool_name = str(su.get("tool_name") or su.get("name") or stype)
            return [
                {
                    "event": "tool_status",
                    "data": {
                        "tool": tool_name,
                        "tool_use_id": str(su.get("step_index", tool_name)),
                        "status": status,
                    },
                }
            ]
        return []
    if ev == "result":
        res = obj.get("result") if isinstance(obj.get("result"), dict) else {}
        sid = res.get("conversation_id") or obj.get("conversation_id")
        status = str(res.get("status") or "SUCCESS").upper()
        if status not in ("SUCCESS", "OK", ""):
            detail = res.get("error") or res.get("response") or f"agy status: {status}"
            return [
                {"event": "error", "data": {"ok": False, "detail": str(detail), "session_id": sid}}
            ]
        dur = res.get("duration_seconds")
        return [
            {
                "event": "done",
                "data": {
                    "ok": True,
                    "result": res.get("response"),
                    "session_id": sid,
                    "conversation_id": sid,
                    "duration_ms": int(dur * 1000) if isinstance(dur, (int, float)) else None,
                },
            }
        ]
    if ev == "error":
        detail = obj.get("error") or obj.get("message") or "Unknown agy error"
        return [{"event": "error", "data": {"ok": False, "detail": str(detail)}}]
    return []


def _normalize_event_obj(obj: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(obj.get("event"), str) and "type" not in obj:
        return _normalize_agy_v1_event(obj)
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
                        "conversation_id": session_id,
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
        if isinstance(delta, dict) and delta.get("type") == "text_delta" and delta.get("text"):
            return [{"event": "assistant_delta", "data": {"text": str(delta["text"])}}]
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
                    "data": {"ok": False, "detail": str(detail), "session_id": session_id},
                }
            ]
        return [
            {
                "event": "done",
                "data": {
                    "ok": True,
                    "result": obj.get("result"),
                    "session_id": session_id,
                    "conversation_id": session_id,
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
