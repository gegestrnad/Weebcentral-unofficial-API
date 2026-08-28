"""Search service: orchestrate fetch + parse + cache for `/search/data`."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.cache import get_cache, get_coalescer
from app.config import Settings
from app.models import SearchResult
from app.schemas import SearchHit, SourceMeta
from app.scraper import search as search_scraper
from app.scraper.client import (
    DirectHTTPFetcher,
    Fetcher,
    build_search_url,
    fetch_with_retry,
)

log = logging.getLogger(__name__)


# Allow-list of parameters we'll forward upstream. Anything else is dropped
# to avoid turning the API into a generic SSRF proxy. (Plan §25.)
_ALLOWED_SEARCH_PARAMS: dict[str, set[str]] = {
    "sort": {"Best Match", "Last Updated", "Newest", "Top Rated", "Name", "Release Year"},
    "order": {"Ascending", "Descending"},
    "official": {"Any", "True", "False"},
    "anime": {"Any", "True", "False"},
    "adult": {"Any", "True", "False"},
    "display_mode": {"Full Display", "Compact Display"},
}


class SearchService:
    """High-level facade for WeebCentral search."""

    def __init__(
        self,
        settings: Settings,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.settings = settings
        self._fetcher = fetcher or DirectHTTPFetcher(settings)

    async def search(
        self,
        *,
        q: str,
        page: int = 1,
        limit: int | None = None,
        sort: str = "Best Match",
        order: str = "Descending",
        official: str = "Any",
        anime: str = "Any",
        adult: str = "Any",
        type: str | None = None,
        tags: list[str] | None = None,
    ) -> tuple[list[SearchHit], SourceMeta, str]:
        """Run a search. Returns (hits, source_meta, cache_state).

        `cache_state` is "hit" | "miss".
        """
        # Validate / sanitize params.
        q = (q or "").strip()
        if not q:
            return [], _source_meta(self.settings.parser_version, "hit"), "hit"

        params: dict[str, Any] = {
            "text": q,
            "sort": _pick("sort", sort, "Best Match"),
            "order": _pick("order", order, "Descending"),
            "official": _pick("official", official, "Any"),
            "anime": _pick("anime", anime, "Any"),
            "adult": _pick("adult", adult, "Any"),
            "display_mode": "Full Display",
        }
        if type:
            params["type"] = type  # validated upstream-side; we don't enforce
        if tags:
            params["included_tag"] = tags

        cache_key = _search_cache_key(params)
        cache = get_cache(self.settings)

        # 1. Try cache.
        cached = cache.get("search", cache_key)
        if cached is not None:
            hits_data = cached["data"]
            hits = [SearchHit(**h) for h in hits_data]
            return hits, _source_meta(self.settings.parser_version, "hit"), "hit"

        # 2. Coalesce concurrent requests for the same key.
        async def _do_fetch() -> tuple[list[SearchHit], str]:
            url = build_search_url(self.settings.weebcentral_base_url, params)
            log.info("search: fetching upstream %s", url)
            result = await fetch_with_retry(
                self._fetcher, url, max_retries=self.settings.upstream_max_retries
            )
            parsed: list[SearchResult] = search_scraper.parse_search_html(
                result.body, base_url=self.settings.weebcentral_base_url
            )
            hits = [SearchHit(**hit.model_dump()) for hit in parsed]
            cache.put(
                "search",
                cache_key,
                [h.model_dump() for h in hits],
                ttl=self.settings.cache_search_ttl,
                parser_version=self.settings.parser_version,
            )
            return hits, "miss"

        coalescer = get_coalescer()
        hits, cache_state = await coalescer.run(f"search:{cache_key}", _do_fetch)
        return hits, _source_meta(self.settings.parser_version, cache_state), cache_state

    async def close(self) -> None:
        if isinstance(self._fetcher, DirectHTTPFetcher):
            await self._fetcher.close()


# ─── Helpers ────────────────────────────────────────────────────────


def _pick(name: str, value: str, default: str) -> str:
    """Return `value` if it's an allowed value for `name`, else `default`."""
    allowed = _ALLOWED_SEARCH_PARAMS.get(name)
    if allowed is None:
        # Field isn't strictly validated (e.g. display_mode has only one allowed value here).
        return value or default
    if value in allowed:
        return value
    log.debug("search: param %s=%r not in allowed set %s — falling back to %r", name, value, allowed, default)
    return default


def _search_cache_key(params: dict[str, Any]) -> str:
    """Stable hashable cache key derived from the upstream params dict."""
    # Sort by key to make the key order-independent.
    return "|".join(f"{k}={params[k]}" for k in sorted(params.keys()))


def _source_meta(parser_version: str, cache_state: str) -> SourceMeta:
    return SourceMeta(
        site="weebcentral",
        last_fetched=datetime.now(timezone.utc),
        parser_version=parser_version,
        cache=cache_state,
    )
