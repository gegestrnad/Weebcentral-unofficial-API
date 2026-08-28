"""`GET /api/v1/health` — liveness probe."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app import __version__
from app.config import Settings, get_settings
from app.schemas import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse, tags=["meta"])
async def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Return service health and basic configuration."""
    return HealthResponse(
        status="ok",
        version=__version__,
        upstream=settings.weebcentral_base_url,
        cache="enabled" if settings.cache_enabled else "disabled",
        parser_version=settings.parser_version,
    )
