from __future__ import annotations

from fastapi import APIRouter

from app.config import get_settings
from app.models import EngineStatusResponse
from app.services.engine_health import collect_engine_status

router = APIRouter(prefix="/api/engines", tags=["engines"])


@router.get("/status", response_model=EngineStatusResponse)
async def get_engines_status() -> EngineStatusResponse:
    settings = get_settings()
    return await collect_engine_status(settings)
