"""Public API response schemas for `/api/v1/*`.

These are intentionally narrower than `app.models` — they hide internal
fields (e.g. `parser_version` lives under `source.parser_version`, not at
the top level) and let us evolve the parser without breaking clients.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

# ─── Shared / common ────────────────────────────────────────────────


class ErrorBody(BaseModel):
    """Structured error response body. Wrapped under `{"error": ...}`."""

    code: str = Field(..., examples=["UPSTREAM_BLOCKED"])
    message: str = Field(..., examples=["WeebCentral temporarily rejected the request."])
    upstream_status: int | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class SourceMeta(BaseModel):
    """Provenance metadata attached to every fetched payload."""

    site: str = "weebcentral"
    last_fetched: datetime
    parser_version: str
    cache: str | None = None  # "hit" | "miss" | "stale" | None


# ─── Search ─────────────────────────────────────────────────────────


class SearchHit(BaseModel):
    id: str
    title: str
    url: str
    slug: str | None = None
    cover_url: str | None = None
    type: str | None = None
    official_translation: bool = False
    anime_adaptation: bool = False


class SearchResponse(BaseModel):
    query: str
    page: int = 1
    sort: str | None = None
    order: str | None = None
    results: list[SearchHit] = Field(default_factory=list)
    source: SourceMeta


# ─── Series metadata ────────────────────────────────────────────────


class RelatedSeriesOut(BaseModel):
    id: str
    title: str
    url: str
    relation: str | None = None


class SeriesOut(BaseModel):
    id: str
    title: str
    url: str

    authors: list[str] = Field(default_factory=list)
    alternative_titles: list[str] = Field(default_factory=list)
    genres: list[str] = Field(default_factory=list)

    type: str | None = None
    status: str | None = None
    release_year: int | None = None

    official_translation: bool = False
    anime_adaptation: bool = False
    adult_content: bool = False

    description: str | None = None

    related_series: list[RelatedSeriesOut] = Field(default_factory=list)
    recommendations: list[RelatedSeriesOut] = Field(default_factory=list)

    cover: dict[str, str] | None = None

    source: SourceMeta


# ─── Chapters ───────────────────────────────────────────────────────


class ChapterOut(BaseModel):
    id: str
    number: float | None = None
    title: str | None = None
    url: str
    published_at: str | None = None
    official: bool = False


class ChaptersResponse(BaseModel):
    series_id: str
    chapters: list[ChapterOut] = Field(default_factory=list)
    source: SourceMeta


# ─── Resolve ────────────────────────────────────────────────────────


class ResolveMatch(BaseModel):
    id: str
    title: str
    url: str
    score: int


class ResolveResponse(BaseModel):
    query: str
    match: ResolveMatch | None = None
    alternatives: list[ResolveMatch] = Field(default_factory=list)


# ─── Health ─────────────────────────────────────────────────────────


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    upstream: str
    cache: str
    parser_version: str


# ─── Debug (development-only) ──────────────────────────────────────


class DebugSeriesResponse(BaseModel):
    source_url: str
    status_code: int | None = None
    fetched_at: datetime
    parser_version: str
    cache: str | None = None
    bytes: int | None = None
