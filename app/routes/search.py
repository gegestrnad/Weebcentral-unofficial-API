"""`GET /api/v1/search` — proxy search to WeebCentral /search/data."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.config import Settings, get_settings
from app.schemas import ErrorResponse, SearchResponse
from app.scraper.client import FetchError
from app.services.search_service import SearchService

log = logging.getLogger(__name__)

router = APIRouter()


def _service(request: Request, settings: Settings = Depends(get_settings)) -> SearchService:
    """Return a process-wide SearchService attached to app.state."""
    svc = getattr(request.app.state, "search_service", None)
    if svc is None:
        svc = SearchService(settings)
        request.app.state.search_service = svc
    return svc


@router.get(
    "/search",
    response_model=SearchResponse,
    responses={
        400: {"model": ErrorResponse, "description": "Empty or invalid query."},
        502: {"model": ErrorResponse, "description": "Upstream network error."},
        503: {"model": ErrorResponse, "description": "Upstream blocked or rate-limited."},
        504: {"model": ErrorResponse, "description": "Upstream timeout."},
    },
    tags=["search"],
)
async def search(
    request: Request,
    q: str = Query(..., min_length=0, description="Search query."),
    page: int = Query(1, ge=1, description="Page number (1-indexed)."),
    limit: int | None = Query(None, ge=1, le=50, description="Max results to return."),
    sort: str = Query("Best Match"),
    order: str = Query("Descending"),
    official: str = Query("Any", pattern="^(Any|True|False)$"),
    anime: str = Query("Any", pattern="^(Any|True|False)$"),
    adult: str = Query("Any", pattern="^(Any|True|False)$"),
    type: str | None = Query(None, description="Upstream series type filter."),
    tags: list[str] | None = Query(None, description="Upstream tag filters."),
) -> SearchResponse:
    """Search WeebCentral series by text query."""
    settings = get_settings()
    svc = _service(request, settings)

    if not q.strip():
        raise HTTPException(status_code=400, detail={
            "error": {"code": "BAD_REQUEST", "message": "Query parameter 'q' is required."}
        })

    try:
        hits, source, _cache_state = await svc.search(
            q=q,
            page=page,
            limit=limit,
            sort=sort,
            order=order,
            official=official,
            anime=anime,
            adult=adult,
            type=type,
            tags=tags,
        )
    except FetchError as e:
        raise _fetch_error_to_http(e) from e

    # Truncate to `limit` if the caller asked for fewer results.
    if limit is not None:
        hits = hits[:limit]

    return SearchResponse(
        query=q,
        page=page,
        sort=sort,
        order=order,
        results=hits,
        source=source,
    )


# ─── Helpers ────────────────────────────────────────────────────────


def _fetch_error_to_http(e: FetchError) -> HTTPException:
    """Translate a FetchError into a FastAPI HTTPException with a structured body."""
    from app.scraper.client import (
        UpstreamBlocked,
        UpstreamNotFound,
        UpstreamRateLimited,
        UpstreamTimeout,
        UpstreamUnavailable,
    )

    if isinstance(e, (UpstreamBlocked, UpstreamUnavailable)):
        status = 503
        code = "UPSTREAM_BLOCKED" if isinstance(e, UpstreamBlocked) else "UPSTREAM_UNAVAILABLE"
    elif isinstance(e, UpstreamRateLimited):
        status, code = 429, "UPSTREAM_RATE_LIMITED"
    elif isinstance(e, UpstreamTimeout):
        status, code = 504, "UPSTREAM_TIMEOUT"
    elif isinstance(e, UpstreamNotFound):
        status, code = 404, "UPSTREAM_NOT_FOUND"
    else:
        status, code = 502, "UPSTREAM_NETWORK_ERROR"
    return HTTPException(
        status_code=status,
        detail={"error": {"code": code, "message": str(e), "upstream_status": e.status_code}},
    )
