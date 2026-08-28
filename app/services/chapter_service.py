"""Chapter service: fetch + parse + cache `/series/{id}/full-chapter-list`."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from app.cache import get_cache, get_coalescer
from app.config import Settings
from app.schemas import ChapterOut, ChaptersResponse, SourceMeta
from app.scraper import chapters as chapters_scraper
from app.scraper.client import (
    DirectHTTPFetcher,
    Fetcher,
    UpstreamNotFound,
    build_chapter_list_url,
    fetch_with_retry,
)

log = logging.getLogger(__name__)

_SERIES_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")


class ChapterService:
    """High-level facade for WeebCentral chapter lists."""

    def __init__(
        self,
        settings: Settings,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.settings = settings
        self._fetcher = fetcher or DirectHTTPFetcher(settings)

    async def get_chapters(self, series_id: str) -> tuple[ChaptersResponse, str]:
        """Fetch the chapter list for `series_id`.

        Returns (response, cache_state).
        Raises ValueError on invalid id format; raises FetchError on upstream failure.
        """
        if not _is_valid_series_id(series_id):
            raise ValueError(f"Invalid series id: {series_id!r}")

        cache_key = series_id
        cache = get_cache(self.settings)

        cached = cache.get("chapters", cache_key)
        if cached is not None:
            chapters = [ChapterOut(**c) for c in cached["data"]]
            return _build_response(series_id, chapters, self.settings.parser_version, "hit"), "hit"

        async def _do_fetch() -> ChaptersResponse:
            url = build_chapter_list_url(self.settings.weebcentral_base_url, series_id)
            log.info("chapters: fetching upstream %s", url)
            try:
                result = await fetch_with_retry(
                    self._fetcher, url, max_retries=self.settings.upstream_max_retries
                )
            except UpstreamNotFound:
                # Treat 404 as an empty chapter list rather than an error.
                log.info("chapters: %s has no chapter list upstream", series_id)
                chapters: list[ChapterOut] = []
            else:
                parsed = chapters_scraper.parse_chapters_html(
                    result.body, base_url=self.settings.weebcentral_base_url
                )
                chapters = [
                    ChapterOut(
                        id=c.id,
                        number=c.number,
                        title=c.title,
                        url=c.url,
                        published_at=c.published_at,
                        official=c.official,
                    )
                    for c in parsed
                ]
            cache.put(
                "chapters",
                cache_key,
                [c.model_dump() for c in chapters],
                ttl=self.settings.cache_chapter_ttl,
                parser_version=self.settings.parser_version,
            )
            return _build_response(series_id, chapters, self.settings.parser_version, "miss")

        coalescer = get_coalescer()
        return await coalescer.run(f"chapters:{series_id}", _do_fetch), "miss"

    async def close(self) -> None:
        if isinstance(self._fetcher, DirectHTTPFetcher):
            await self._fetcher.close()


# ─── Helpers ────────────────────────────────────────────────────────


def _is_valid_series_id(series_id: str) -> bool:
    return bool(_SERIES_ID_RE.match(series_id))


def _build_response(
    series_id: str,
    chapters: list[ChapterOut],
    parser_version: str,
    cache_state: str,
) -> ChaptersResponse:
    return ChaptersResponse(
        series_id=series_id,
        chapters=chapters,
        source=SourceMeta(
            site="weebcentral",
            last_fetched=datetime.now(timezone.utc),
            parser_version=parser_version,
            cache=cache_state,
        ),
    )
