from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from app.routers import engines, projects
from app.services.job_registry import JobRegistry


def create_app() -> FastAPI:
    app = FastAPI(title="Ezy-Rig v2 Backend", version="2.0.0")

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

    app.include_router(engines.router)
    app.include_router(projects.router)

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, request: Request) -> dict[str, object]:
        registry: JobRegistry = request.app.state.job_registry
        if not registry.cancel(job_id):
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        return {"cancelled": True, "job_id": job_id}

    return app


app = create_app()
