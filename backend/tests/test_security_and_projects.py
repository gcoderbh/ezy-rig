from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.security import assert_within, safe_resolve, validate_slug


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGBA", (8, 8), (255, 0, 128, 255))
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_safe_resolve_blocks_traversal(tmp_path: Path) -> None:
    nested = tmp_path / "refs" / "hero.png"
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_bytes(b"ok")

    resolved = safe_resolve(tmp_path, "refs/hero.png")
    assert resolved == nested.resolve()
    assert assert_within(tmp_path, resolved) == nested.resolve()

    with pytest.raises(ValueError):
        safe_resolve(tmp_path, "../secret")

    with pytest.raises(ValueError):
        safe_resolve(tmp_path, "/etc/passwd")

    with pytest.raises(ValueError):
        safe_resolve(tmp_path, "refs/../../outside.txt")

    with pytest.raises(ValueError):
        validate_slug("../bad")

    assert validate_slug("hero-knight_01") == "hero-knight_01"


def test_project_crud_and_refs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EZY_RIG_WORKSPACE_ROOT", str(tmp_path))
    app = create_app()
    client = TestClient(app)

    # Create project
    resp = client.post("/api/projects", json={"name": "Hero Knight", "style": "pixel_art"})
    assert resp.status_code == 201, resp.text
    project = resp.json()
    project_id = project["id"]
    assert project["name"] == "Hero Knight"
    assert project["style"] == "pixel_art"
    assert project["master_blueprint"] is None

    # List & get project
    list_resp = client.get("/api/projects")
    assert list_resp.status_code == 200
    assert any(p["id"] == project_id for p in list_resp.json())

    get_resp = client.get(f"/api/projects/{project_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == project_id

    # Upload PNG ref as master blueprint
    png_bytes = _make_png_bytes()
    upload_resp = client.post(
        f"/api/projects/{project_id}/refs",
        files={"file": ("blueprint.png", png_bytes, "image/png")},
        data={"is_master_blueprint": "true"},
    )
    assert upload_resp.status_code == 201, upload_resp.text
    ref = upload_resp.json()
    assert ref["filename"] == "blueprint.png"
    assert ref["is_master_blueprint"] is True
    assert ref["rel_path"] == "refs/blueprint.png"

    # Verify master_blueprint persisted on project
    proj_after = client.get(f"/api/projects/{project_id}").json()
    assert proj_after["master_blueprint"] == "refs/blueprint.png"

    # Fetch ref via safe static file serving
    file_resp = client.get(f"/api/projects/{project_id}/files/refs/blueprint.png")
    assert file_resp.status_code == 200
    assert file_resp.content == png_bytes

    # Block path traversal with 400 (percent-encoded so httpx doesn't normalize it away)
    trav_resp = client.get(f"/api/projects/{project_id}/files/..%2F..%2Fproject.json")
    assert trav_resp.status_code == 400

    # Delete ref
    del_ref = client.delete(f"/api/projects/{project_id}/refs/blueprint.png")
    assert del_ref.status_code == 200
    assert client.get(f"/api/projects/{project_id}/refs").json() == []
    assert client.get(f"/api/projects/{project_id}").json()["master_blueprint"] is None

    # Delete project
    del_proj = client.delete(f"/api/projects/{project_id}")
    assert del_proj.status_code == 200
    assert client.get(f"/api/projects/{project_id}").status_code == 404


def test_job_registry_cancel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EZY_RIG_WORKSPACE_ROOT", str(tmp_path))
    app = create_app()
    client = TestClient(app)

    # Unknown job -> 404
    unknown_resp = client.post("/api/jobs/nonexistent-job/cancel")
    assert unknown_resp.status_code == 404

    # Register a real dummy subprocess that sleeps until terminated
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        app.state.job_registry.register("job-123", proc)
        cancel_resp = client.post("/api/jobs/job-123/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["cancelled"] is True
        proc.wait(timeout=5)
        assert proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
