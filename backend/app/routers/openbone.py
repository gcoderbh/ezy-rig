from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.config import get_settings
from app.models import (
    OpenBoneAutoRigRequest,
    OpenBoneCallToolRequest,
    OpenBoneExportGodotRequest,
    OpenBoneNewRequest,
    OpenBoneRenderRequest,
    ProjectMeta,
)
from app.security import safe_resolve, sanitize_filename
from app.services.openbone_mcp import (
    SECONDARY_MOTION_KEYWORDS,
    OpenBoneMcpClient,
    OpenBoneMcpError,
    extract_image_bytes,
    extract_text_payload,
    group_tools,
    sanitize_tool_paths,
)
from app.services.project_store import ProjectStore

router = APIRouter(tags=["openbone"])


def _load_project(project_id: str) -> tuple[ProjectMeta, Path]:
    store = ProjectStore(get_settings().workspace_root)
    try:
        return store.get_project(project_id), store.project_dir(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _resolve_obone_path(proj_dir: Path, filename: str) -> tuple[Path, str]:
    safe_name = sanitize_filename(filename)
    if not safe_name.endswith(".obone"):
        safe_name = f"{safe_name}.obone"
    rel_path = f"openbone/{safe_name}"
    obone_path = safe_resolve(proj_dir, rel_path)
    obone_path.parent.mkdir(parents=True, exist_ok=True)
    return obone_path, rel_path


def _check_tool(tool_name: str, result: dict[str, Any]) -> Any:
    payload = extract_text_payload(result)
    if result.get("isError"):
        detail = f"OpenBone tool '{tool_name}' failed: {payload}"
        raise HTTPException(status_code=502, detail=detail)
    return payload


@router.get("/api/openbone/tools")
async def list_openbone_tools() -> dict[str, Any]:
    try:
        async with OpenBoneMcpClient(settings=get_settings(), use_bridge=False) as client:
            tools = await client.list_tools()
            return {
                "total_count": len(tools),
                "server_info": client.server_info,
                "groups": group_tools(tools),
                "tools": tools,
            }
    except OpenBoneMcpError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/projects/{project_id}/openbone/new")
async def openbone_new_project(
    project_id: str,
    payload: OpenBoneNewRequest,
) -> dict[str, Any]:
    meta, proj_dir = _load_project(project_id)
    try:
        obone_path, rel_path = _resolve_obone_path(proj_dir, payload.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        async with OpenBoneMcpClient(
            settings=get_settings(),
            project_path=None,
            use_bridge=payload.use_bridge,
        ) as client:
            new_args = {
                "name": payload.name or meta.name,
                "path": str(obone_path),
                "overwrite": payload.overwrite,
                "width": payload.width,
                "height": payload.height,
            }
            new_data = _check_tool("new_project", await client.call_tool("new_project", new_args))
            save_res = await client.call_tool("save_project", {"path": str(obone_path)})
            _check_tool("save_project", save_res)
    except OpenBoneMcpError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "ok": True,
        "rel_path": rel_path,
        "file_url": f"/api/projects/{project_id}/files/{rel_path}",
        "result": new_data,
    }


@router.post("/api/projects/{project_id}/openbone/import-parts")
async def openbone_import_parts(
    project_id: str,
    files: list[UploadFile] = File(...),
    filename: str = Form("character.obone"),
    embed: bool = Form(True),
    key_color: bool = Form(False),
    trim: bool = Form(False),
    attach_to_root: bool = Form(True),
    use_bridge: bool = Form(False),
) -> dict[str, Any]:
    _meta, proj_dir = _load_project(project_id)
    if not files:
        raise HTTPException(status_code=400, detail="At least one image part file is required")

    try:
        obone_path, obone_rel = _resolve_obone_path(proj_dir, filename)
        safe_resolve(proj_dir, "openbone/parts").mkdir(parents=True, exist_ok=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    saved_parts: list[tuple[str, str, Path]] = []
    for upload in files:
        raw = await upload.read()
        try:
            safe_name = sanitize_filename(upload.filename or "part.png")
            part_rel = f"openbone/parts/{safe_name}"
            part_path = safe_resolve(proj_dir, part_rel)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        part_path.write_bytes(raw)
        saved_parts.append((Path(safe_name).stem, part_rel, part_path))

    imported: list[dict[str, Any]] = []
    try:
        async with OpenBoneMcpClient(
            settings=get_settings(),
            project_path=obone_path,
            use_bridge=use_bridge,
        ) as client:
            for part_name, part_rel, part_path in saved_parts:
                ops: list[dict[str, Any]] = []
                if key_color:
                    ops.append({"op": "keyColor"})
                if trim:
                    ops.append({"op": "trim"})

                if ops:
                    out_proc = safe_resolve(proj_dir, f"openbone/parts/{part_name}_processed.png")
                    res = await client.call_tool(
                        "process_image",
                        {
                            "input": str(part_path),
                            "out": str(out_proc),
                            "ops": ops,
                            "importAs": part_name,
                        },
                    )
                    _check_tool("process_image", res)
                else:
                    res = await client.call_tool(
                        "import_image",
                        {"path": str(part_path), "name": part_name, "embed": embed},
                    )
                    _check_tool("import_image", res)

                if attach_to_root:
                    _check_tool(
                        "add_slot",
                        await client.call_tool("add_slot", {"name": part_name, "bone": "root"}),
                    )
                    _check_tool(
                        "add_region",
                        await client.call_tool(
                            "add_region",
                            {"slot": part_name, "image": part_name, "name": part_name},
                        ),
                    )
                imported.append(
                    {
                        "name": part_name,
                        "rel_path": part_rel,
                        "url": f"/api/projects/{project_id}/files/{part_rel}",
                    }
                )
            save_res = await client.call_tool("save_project", {"path": str(obone_path)})
            _check_tool("save_project", save_res)
    except OpenBoneMcpError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"ok": True, "obone_rel_path": obone_rel, "parts": imported}


@router.post("/api/projects/{project_id}/openbone/autorig")
async def openbone_autorig(
    project_id: str,
    payload: OpenBoneAutoRigRequest,
) -> dict[str, Any]:
    _meta, proj_dir = _load_project(project_id)
    try:
        obone_path, obone_rel = _resolve_obone_path(proj_dir, payload.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    autorig_args: dict[str, Any] = {
        "ik": payload.ik,
        "details": payload.details,
        "dryRun": payload.dry_run,
    }
    if payload.slots:
        autorig_args["slots"] = payload.slots
    if payload.root:
        autorig_args["root"] = payload.root

    steps: list[str] = []
    try:
        async with OpenBoneMcpClient(
            settings=get_settings(),
            project_path=obone_path,
            use_bridge=payload.use_bridge,
        ) as client:
            rig_data = _check_tool("auto_rig", await client.call_tool("auto_rig", autorig_args))
            steps.append("auto_rig")

            bones: list[str] = []
            slots: list[str] = list(payload.slots or [])
            part_attachments: dict[str, str] = {}
            if isinstance(rig_data, dict):
                bones = [
                    str(b["name"])
                    for b in rig_data.get("bones") or []
                    if isinstance(b, dict) and b.get("name")
                ]
                for p in rig_data.get("parts") or []:
                    if isinstance(p, dict) and p.get("slot"):
                        sid = str(p["slot"])
                        if p.get("name"):
                            part_attachments[sid] = str(p["name"])
                if not slots:
                    slots = [
                        str(p["slot"])
                        for p in rig_data.get("parts") or []
                        if isinstance(p, dict) and p.get("slot")
                    ]

            if not payload.dry_run:
                if payload.trace_mesh:
                    for slot_id in slots:
                        _check_tool(
                            "trace_mesh",
                            await client.call_tool(
                                "trace_mesh",
                                {
                                    "slot": slot_id,
                                    "maxHull": payload.trace_max_hull,
                                    "interior": payload.trace_interior,
                                },
                            ),
                        )
                    steps.append("trace_mesh")

                if payload.auto_weights and bones:
                    doc = _check_tool(
                        "get_document",
                        await client.call_tool("get_document", {"section": "skeleton"}),
                    )
                    if isinstance(doc, dict):
                        for s in doc.get("slots") or []:
                            if isinstance(s, dict) and s.get("attachment"):
                                att = str(s["attachment"])
                                for key in ("id", "name"):
                                    if s.get(key):
                                        part_attachments[str(s[key])] = att
                    for slot_id in slots:
                        attachment = part_attachments.get(slot_id, slot_id)
                        _check_tool(
                            "auto_weights",
                            await client.call_tool(
                                "auto_weights",
                                {"slot": slot_id, "attachment": attachment, "bones": bones},
                            ),
                        )
                    steps.append("auto_weights")

                if payload.ik_constraints:
                    for item in payload.ik_constraints:
                        ik_res = await client.call_tool("add_ik_constraint", item)
                        _check_tool("add_ik_constraint", ik_res)
                    steps.append("add_ik_constraint")

                if payload.physics:
                    targets = list(payload.physics_bones or [])
                    if not targets:
                        targets = [
                            b
                            for b in bones
                            if any(kw in b.lower() for kw in SECONDARY_MOTION_KEYWORDS)
                        ]
                    if not targets and bones:
                        targets = [bones[-1]]
                    for bone_name in targets:
                        _check_tool(
                            "add_physics_constraint",
                            await client.call_tool("add_physics_constraint", {"bone": bone_name}),
                        )
                    if targets:
                        steps.append("add_physics_constraint")

                save_res = await client.call_tool("save_project", {"path": str(obone_path)})
                _check_tool("save_project", save_res)
                steps.append("save_project")
    except OpenBoneMcpError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"ok": True, "obone_rel_path": obone_rel, "steps": steps, "auto_rig": rig_data}


@router.post("/api/projects/{project_id}/openbone/render")
async def openbone_render(
    project_id: str,
    payload: OpenBoneRenderRequest,
) -> dict[str, Any]:
    _meta, proj_dir = _load_project(project_id)
    try:
        obone_path, _obone_rel = _resolve_obone_path(proj_dir, payload.filename)
        safe_resolve(proj_dir, "openbone/renders").mkdir(parents=True, exist_ok=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    try:
        async with OpenBoneMcpClient(
            settings=get_settings(),
            project_path=obone_path,
            use_bridge=payload.use_bridge,
        ) as client:
            if payload.mode == "frame":
                args: dict[str, Any] = {
                    "scale": payload.scale,
                    "showBones": True if payload.show_bones is None else payload.show_bones,
                    "wireframe": payload.wireframe,
                }
                if payload.animation:
                    args["animation"] = payload.animation
                if payload.time is not None:
                    args["time"] = payload.time
                if payload.state_machine is not None:
                    args["stateMachine"] = payload.state_machine
                if payload.skin:
                    args["skin"] = payload.skin

                res = await client.call_tool("render_frame", args)
                _check_tool("render_frame", res)
                extracted = extract_image_bytes(res)
                if extracted is None:
                    raise HTTPException(status_code=502, detail="render_frame returned no image")
                png_bytes, mime_type = extracted
                rel_path = f"openbone/renders/{ts}.png"
                safe_resolve(proj_dir, rel_path).write_bytes(png_bytes)
                return {
                    "preview_url": f"/api/projects/{project_id}/files/{rel_path}",
                    "rel_path": rel_path,
                    "mime_type": mime_type,
                    "size_bytes": len(png_bytes),
                }

            rel_path = f"openbone/renders/{ts}.gif"
            out_path = safe_resolve(proj_dir, rel_path)
            gif_args: dict[str, Any] = {
                "duration": payload.duration,
                "fps": payload.fps,
                "scale": min(payload.scale, 2.0),
                "showBones": False if payload.show_bones is None else payload.show_bones,
                "out": str(out_path),
            }
            if payload.animation:
                gif_args["animation"] = payload.animation
            if payload.state_machine is not None:
                gif_args["stateMachine"] = payload.state_machine
            if payload.skin:
                gif_args["skin"] = payload.skin

            res = await client.call_tool("render_gif", gif_args)
            _check_tool("render_gif", res)
            if not out_path.is_file():
                extracted = extract_image_bytes(res)
                if extracted is not None:
                    out_path.write_bytes(extracted[0])
            size_bytes = out_path.stat().st_size if out_path.is_file() else 0
            return {
                "preview_url": f"/api/projects/{project_id}/files/{rel_path}",
                "rel_path": rel_path,
                "mime_type": "image/gif",
                "size_bytes": size_bytes,
            }
    except OpenBoneMcpError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/api/projects/{project_id}/openbone/export-godot")
async def openbone_export_godot(
    project_id: str,
    payload: OpenBoneExportGodotRequest,
) -> dict[str, Any]:
    _meta, proj_dir = _load_project(project_id)
    try:
        obone_path, _obone_rel = _resolve_obone_path(proj_dir, payload.filename)
        safe_resolve(proj_dir, "exports").mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        default_stem = f"openbone_{payload.mode}_{ts}"
        stem = sanitize_filename(payload.out_name) if payload.out_name else default_stem
        ext = {"spritesheet": ".zip", "obone": ".obone", "obonb": ".obonb"}[payload.mode]
        out_filename = stem if stem.endswith(ext) else f"{stem}{ext}"
        rel_path = f"exports/{out_filename}"
        out_path = safe_resolve(proj_dir, rel_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if payload.mode == "spritesheet":
        export_args: dict[str, Any] = {
            "format": "spritesheet",
            "engine": "godot",
            "transparent": payload.transparent,
            "fps": payload.fps,
            "scale": payload.scale,
            "out": str(out_path),
        }
        if payload.animation:
            export_args["animation"] = payload.animation
        if payload.animations:
            export_args["animations"] = payload.animations
    elif payload.mode == "obone":
        export_args = {"format": "obone", "embed": payload.embed, "out": str(out_path)}
    else:
        export_args = {
            "format": "obonb",
            "pack": payload.pack,
            "embed": payload.embed,
            "out": str(out_path),
        }

    try:
        async with OpenBoneMcpClient(
            settings=get_settings(),
            project_path=obone_path,
            use_bridge=payload.use_bridge,
        ) as client:
            detail = _check_tool("export_file", await client.call_tool("export_file", export_args))
    except OpenBoneMcpError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    size_bytes = out_path.stat().st_size if out_path.is_file() else 0
    return {
        "download_url": f"/api/projects/{project_id}/files/{rel_path}",
        "rel_path": rel_path,
        "size_bytes": size_bytes,
        "mode": payload.mode,
        "detail": detail,
    }


@router.post("/api/projects/{project_id}/openbone/call-tool")
async def openbone_call_tool(
    project_id: str,
    payload: OpenBoneCallToolRequest,
) -> dict[str, Any]:
    _meta, proj_dir = _load_project(project_id)
    try:
        obone_path, _obone_rel = _resolve_obone_path(proj_dir, payload.filename)
        sanitized_args = sanitize_tool_paths(payload.arguments, proj_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        async with OpenBoneMcpClient(
            settings=get_settings(),
            project_path=obone_path,
            use_bridge=payload.use_bridge,
        ) as client:
            result = await client.call_tool(payload.tool, sanitized_args)
    except OpenBoneMcpError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"ok": not bool(result.get("isError")), "tool": payload.tool, "result": result}
