"""`GET /api/v1/series/{id}` and `/api/v1/series/{id}/chapters`
+ convenience `GET /api/v1/series/resolve`."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.config import Settings, get_settings
from app.schemas import (
    ChaptersResponse,
    ErrorResponse,
    ResolveMatch,
    ResolveResponse,
    SeriesOut,
)
from app.scraper.client import FetchError
from app.services.chapter_service import ChapterService
from app.services.matcher import score_candidate
from app.services.search_service import SearchService
from app.services.series_service import SeriesService

log = logging.getLogger(__name__)

router = APIRouter()


# ─── Service factories (process-wide singletons on app.state) ───────


def _series_service(request: Request, settings: Settings = Depends(get_settings)) -> SeriesService:
    svc = getattr(request.app.state, "series_service", None)
    if svc is None:
        svc = SeriesService(settings)
        request.app.state.series_service = svc
    return svc


def _chapter_service(request: Request, settings: Settings = Depends(get_settings)) -> ChapterService:
    svc = getattr(request.app.state, "chapter_service", None)
    if svc is None:
        svc = ChapterService(settings)
        request.app.state.chapter_service = svc
    return svc


def _search_service(request: Request, settings: Settings = Depends(get_settings)) -> SearchService:
    svc = getattr(request.app.state, "search_service", None)
    if svc is None:
        svc = SearchService(settings)
        request.app.state.search_service = svc
    return svc


# ─── /series/resolve ────────────────────────────────────────────────


@router.get(
    "/series/resolve",
    response_model=ResolveResponse,
    response_model_exclude_none=True,
    tags=["series"],
)
async def resolve_series(
    request: Request,
    q: str = Query(..., min_length=1, description="Title to resolve."),
    threshold: int = Query(60, ge=0, le=100, description="Minimum score to accept a match."),
) -> ResolveResponse:
    """Best-effort title → series resolution.

    Runs an upstream search, scores every candidate against the query, and
    returns the best match plus any near-misses (score ≥ 60 by default).
    If no candidate meets `threshold`, `match` is `null` and `alternatives`
    may still contain low-confidence matches for the caller to inspect.
    """
    settings = get_settings()
    search_svc = _search_service(request, settings)
    try:
        hits, _source, _ = await search_svc.search(q=q)
    except FetchError as e:
        raise _fetch_error_to_http(e) from e

    if not hits:
        return ResolveResponse(query=q, match=None, alternatives=[])

    # Score each candidate. We don't have alternative_titles on SearchHit,
    # so we just score against the canonical title.
    scored = [
        (score_candidate(q, title=h.title, alternative_titles=None), h) for h in hits
    ]
    # Sort: highest score first, then by upstream sort order.
    scored.sort(key=lambda kv: (-kv[0].score,))

    # If the top hit's score is high enough, it's the match. Lower-scored
    # hits (≥ 60) are returned as alternatives.
    top_score, top_hit = scored[0]
    match: ResolveMatch | None = None
    alternatives: list[ResolveMatch] = []
    if top_score.score >= threshold:
        match = ResolveMatch(
            id=top_hit.id, title=top_hit.title, url=top_hit.url, score=top_score.score
        )
        for s, h in scored[1:]:
            if s.score >= 60:
                alternatives.append(
                    ResolveMatch(id=h.id, title=h.title, url=h.url, score=s.score)
                )
    else:
        # No confident match — surface the top 5 candidates as alternatives
        # so the caller can disambiguate manually.
        for s, h in scored[:5]:
            alternatives.append(
                ResolveMatch(id=h.id, title=h.title, url=h.url, score=s.score)
            )
    return ResolveResponse(query=q, match=match, alternatives=alternatives)


# ─── /series/{id} ────────────────────────────────────────────────────


@router.get(
    "/series/{series_id}",
    response_model=SeriesOut,
    response_model_exclude_none=True,
    responses={
        400: {"model": ErrorResponse, "description": "Invalid series ID format."},
        404: {"model": ErrorResponse, "description": "Series not found upstream."},
        502: {"model": ErrorResponse, "description": "Upstream network error."},
        503: {"model": ErrorResponse, "description": "Upstream blocked or rate-limited."},
        504: {"model": ErrorResponse, "description": "Upstream timeout."},
    },
    tags=["series"],
)
async def get_series(
    request: Request,
    series_id: str,
) -> SeriesOut:
    """Return normalized series metadata."""
    settings = get_settings()
    svc = _series_service(request, settings)
    try:
        out, _source, _cache = await svc.get_series(series_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail={
            "error": {"code": "BAD_REQUEST", "message": str(e)}
        }) from e
    except FetchError as e:
        raise _fetch_error_to_http(e) from e
    if out is None:
        raise HTTPException(status_code=404, detail={
            "error": {"code": "SERIES_NOT_FOUND", "message": f"Series {series_id} not found upstream."}
        })
    return out


# ─── /series/{id}/chapters ──────────────────────────────────────────


@router.get(
    "/series/{series_id}/chapters",
    response_model=ChaptersResponse,
    response_model_exclude_none=True,
    responses={
        400: {"model": ErrorResponse, "description": "Invalid series ID format."},
        502: {"model": ErrorResponse, "description": "Upstream network error."},
        503: {"model": ErrorResponse, "description": "Upstream blocked or rate-limited."},
        504: {"model": ErrorResponse, "description": "Upstream timeout."},
    },
    tags=["series"],
)
async def get_chapters(
    request: Request,
    series_id: str,
    limit: int | None = Query(None, ge=1, le=5000, description="Max chapters to return."),
    offset: int = Query(0, ge=0, description="Number of chapters to skip (from the start)."),
) -> ChaptersResponse:
    """Return the full chapter list for a series."""
    settings = get_settings()
    svc = _chapter_service(request, settings)
    try:
        resp, _cache = await svc.get_chapters(series_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail={
            "error": {"code": "BAD_REQUEST", "message": str(e)}
        }) from e
    except FetchError as e:
        raise _fetch_error_to_http(e) from e
    if offset:
        resp.chapters = resp.chapters[offset:]
    if limit is not None:
        resp.chapters = resp.chapters[:limit]
    return resp


# ─── Helper ─────────────────────────────────────────────────────────


def _fetch_error_to_http(e: FetchError) -> HTTPException:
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
