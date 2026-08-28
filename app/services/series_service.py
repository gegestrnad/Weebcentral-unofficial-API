"""Series service: fetch + parse + cache the series metadata page."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from app.cache import get_cache, get_coalescer
from app.config import Settings
from app.models import SeriesMetadata
from app.schemas import RelatedSeriesOut, SeriesOut, SourceMeta
from app.scraper import series as series_scraper
from app.scraper.client import (
    DirectHTTPFetcher,
    Fetcher,
    UpstreamNotFound,
    build_series_url,
    fetch_with_retry,
)

log = logging.getLogger(__name__)

# Series IDs observed upstream are 26-character uppercase base32 ULIDs.
# Validate loosely so future ID formats don't break us.
_SERIES_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")


class SeriesService:
    """High-level facade for WeebCentral series metadata."""

    def __init__(
        self,
        settings: Settings,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.settings = settings
        self._fetcher = fetcher or DirectHTTPFetcher(settings)

    async def get_series(self, series_id: str) -> tuple[SeriesOut | None, SourceMeta, str]:
        """Fetch normalized series metadata.

        Returns (series_or_none, source_meta, cache_state).
        Returns (None, source_meta, "miss") on 404.
        Raises ValueError on invalid id format; raises FetchError on upstream failure.
        """
        if not _is_valid_series_id(series_id):
            raise ValueError(f"Invalid series id: {series_id!r}")

        cache_key = series_id
        cache = get_cache(self.settings)

        cached = cache.get("series", cache_key)
        if cached is not None:
            out = _to_out(cached["data"], self.settings.parser_version, "hit")
            return out, _source(self.settings.parser_version, "hit"), "hit"

        async def _do_fetch() -> tuple[SeriesOut | None, str]:
            url = build_series_url(self.settings.weebcentral_base_url, series_id)
            log.info("series: fetching upstream %s", url)
            try:
                result = await fetch_with_retry(
                    self._fetcher, url, max_retries=self.settings.upstream_max_retries
                )
            except UpstreamNotFound:
                log.info("series: %s not found upstream", series_id)
                return None, "miss"
            meta: SeriesMetadata = series_scraper.parse_series_html(
                result.body,
                series_id=series_id,
                base_url=self.settings.weebcentral_base_url,
                parser_version=self.settings.parser_version,
                fetched_at=datetime.now(timezone.utc),
            )
            data = meta.model_dump(mode="json")
            cache.put(
                "series",
                cache_key,
                data,
                ttl=self.settings.cache_series_ttl,
                parser_version=self.settings.parser_version,
            )
            return _to_out(data, self.settings.parser_version, "miss"), "miss"

        coalescer = get_coalescer()
        out, cache_state = await coalescer.run(f"series:{series_id}", _do_fetch)
        if out is None:
            return None, _source(self.settings.parser_version, cache_state), cache_state
        return out, _source(self.settings.parser_version, cache_state), cache_state

    async def close(self) -> None:
        if isinstance(self._fetcher, DirectHTTPFetcher):
            await self._fetcher.close()


# ─── Helpers ────────────────────────────────────────────────────────


def _is_valid_series_id(series_id: str) -> bool:
    """Loose validation — only allows alphanumeric 10-40 char IDs. (Plan §25.)"""
    return bool(_SERIES_ID_RE.match(series_id))


def _to_out(data: dict[str, Any], parser_version: str, cache_state: str) -> SeriesOut:
    """Convert an internal SeriesMetadata dict into the public SeriesOut schema."""
    # pydantic v2 with model_dump(mode="json") serializes enums to their values,
    # so `type`/`status` are already plain strings. We just need to assemble
    # the related_series and recommendations list of RelatedSeriesOut models.
    related: list[RelatedSeriesOut] = [
        RelatedSeriesOut(
            id=item["id"],
            title=item["title"],
            url=item["url"],
            relation=item.get("relation"),
        )
        for item in (data.get("related_series") or [])
    ]
    recommendations: list[RelatedSeriesOut] = [
        RelatedSeriesOut(
            id=item["id"],
            title=item["title"],
            url=item["url"],
            relation=item.get("relation"),
        )
        for item in (data.get("recommendations") or [])
    ]
    return SeriesOut(
        id=data["id"],
        title=data["title"],
        url=data["url"],
        authors=data.get("authors") or [],
        alternative_titles=data.get("alternative_titles") or [],
        genres=data.get("genres") or [],
        type=data.get("type"),
        status=data.get("status"),
        release_year=data.get("release_year"),
        official_translation=bool(data.get("official_translation")),
        anime_adaptation=bool(data.get("anime_adaptation")),
        adult_content=bool(data.get("adult_content")),
        description=data.get("description"),
        related_series=related,
        recommendations=recommendations,
        cover=data.get("cover"),
        source=_source(parser_version, cache_state),
    )


def _source(parser_version: str, cache_state: str) -> SourceMeta:
    return SourceMeta(
        site="weebcentral",
        last_fetched=datetime.now(timezone.utc),
        parser_version=parser_version,
        cache=cache_state,
    )
