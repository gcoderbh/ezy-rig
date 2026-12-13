from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from app.routers import (
    engines,
    openbone,
    openbone_gait,
    orchestrator,
    projects,
    sprite_forge,
    spritegen,
)
from app.services.job_registry import JobRegistry
from app.services.spritegen_bridge import CurationServerManager


def create_app() -> FastAPI:
    curation_manager = CurationServerManager()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            curation_manager.stop_all()

    app = FastAPI(title="Ezy-Rig v2 Backend", version="2.0.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.job_registry = JobRegistry()
    app.state.curation_manager = curation_manager

    app.include_router(engines.router)
    app.include_router(projects.router)
    app.include_router(spritegen.router)
    app.include_router(openbone.router)
    app.include_router(openbone_gait.router)
    app.include_router(orchestrator.router)
    app.include_router(sprite_forge.router)

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, request: Request) -> dict[str, object]:
        registry: JobRegistry = request.app.state.job_registry
        if not registry.cancel(job_id):
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        return {"cancelled": True, "job_id": job_id}

    return app


app = create_app()
