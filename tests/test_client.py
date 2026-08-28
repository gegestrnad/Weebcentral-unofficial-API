"""Tests for the HTTP client (DirectHTTPFetcher + retry + challenge detection)."""
from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.scraper.client import (
    DirectHTTPFetcher,
    UpstreamBlocked,
    UpstreamNotFound,
    UpstreamRateLimited,
    UpstreamTimeout,
    UpstreamUnavailable,
    _looks_like_challenge,
    build_chapter_list_url,
    build_chapter_url,
    build_search_url,
    build_series_url,
    fetch_with_retry,
)

# ─── URL builders ───────────────────────────────────────────────────


def test_build_series_url_with_slug():
    assert build_series_url("https://weebcentral.com", "01ABC", "Solo-Leveling") == \
        "https://weebcentral.com/series/01ABC/Solo-Leveling"


def test_build_series_url_without_slug():
    assert build_series_url("https://weebcentral.com", "01ABC") == \
        "https://weebcentral.com/series/01ABC"


def test_build_series_url_strips_trailing_slash():
    assert build_series_url("https://weebcentral.com/", "01ABC") == \
        "https://weebcentral.com/series/01ABC"


def test_build_chapter_list_url():
    assert build_chapter_list_url("https://weebcentral.com", "01ABC") == \
        "https://weebcentral.com/series/01ABC/full-chapter-list"


def test_build_chapter_url():
    assert build_chapter_url("https://weebcentral.com", "01XYZ") == \
        "https://weebcentral.com/chapters/01XYZ"


def test_build_search_url():
    url = build_search_url("https://weebcentral.com", {"text": "berserk", "sort": "Best Match"})
    assert url.startswith("https://weebcentral.com/search/data?")
    assert "text=berserk" in url
    assert "sort=Best+Match" in url


# ─── Challenge-page detection ───────────────────────────────────────


def test_looks_like_challenge_cloudflare():
    body = "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body></body></html>"
    assert _looks_like_challenge(body) is True


def test_looks_like_challenge_cf_platform():
    body = '<html><script src="/cdn-cgi/challenge-platform/h/g/orchestrate/jsch/v1"></script></html>'
    assert _looks_like_challenge(body) is True


def test_looks_like_challenge_normal_page():
    body = "<!DOCTYPE html><html><head><title>Solo Leveling</title></head><body><h1>Solo Leveling</h1></body></html>"
    assert _looks_like_challenge(body) is False


def test_looks_like_challenge_empty():
    assert _looks_like_challenge("") is False


# ─── DirectHTTPFetcher error classification ────────────────────────


def _settings() -> Settings:
    return Settings(cache_enabled=False, upstream_max_retries=0, upstream_max_concurrency=2)


@pytest.mark.asyncio
async def test_fetcher_200_returns_body():
    """A 200 response with real content returns a FetchResult."""
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html><body>real content</body></html>")

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    fetcher = DirectHTTPFetcher(_settings(), client=client)
    try:
        result = await fetcher.get("https://weebcentral.com/series/01ABC")
        assert result.status == 200
        assert "real content" in result.body
    finally:
        await fetcher.close()


@pytest.mark.asyncio
async def test_fetcher_200_with_challenge_raises_blocked():
    """A 200 response that contains a Cloudflare challenge should raise UpstreamBlocked."""
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html><head><title>Just a moment...</title></head></html>")

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    fetcher = DirectHTTPFetcher(_settings(), client=client)
    try:
        with pytest.raises(UpstreamBlocked):
            await fetcher.get("https://weebcentral.com/search/data")
    finally:
        await fetcher.close()


@pytest.mark.asyncio
async def test_fetcher_403_raises_blocked():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    fetcher = DirectHTTPFetcher(_settings(), client=client)
    try:
        with pytest.raises(UpstreamBlocked):
            await fetcher.get("https://weebcentral.com/series/01ABC")
    finally:
        await fetcher.close()


@pytest.mark.asyncio
async def test_fetcher_404_raises_not_found():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="not found")
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    fetcher = DirectHTTPFetcher(_settings(), client=client)
    try:
        with pytest.raises(UpstreamNotFound):
            await fetcher.get("https://weebcentral.com/series/01ABC")
    finally:
        await fetcher.close()


@pytest.mark.asyncio
async def test_fetcher_429_raises_rate_limited():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="slow down")
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    fetcher = DirectHTTPFetcher(_settings(), client=client)
    try:
        with pytest.raises(UpstreamRateLimited):
            await fetcher.get("https://weebcentral.com/series/01ABC")
    finally:
        await fetcher.close()


@pytest.mark.asyncio
async def test_fetcher_500_raises_unavailable():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="internal error")
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    fetcher = DirectHTTPFetcher(_settings(), client=client)
    try:
        with pytest.raises(UpstreamUnavailable):
            await fetcher.get("https://weebcentral.com/series/01ABC")
    finally:
        await fetcher.close()


@pytest.mark.asyncio
async def test_fetcher_timeout_raises_upstream_timeout():
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    fetcher = DirectHTTPFetcher(_settings(), client=client)
    try:
        with pytest.raises(UpstreamTimeout):
            await fetcher.get("https://weebcentral.com/series/01ABC")
    finally:
        await fetcher.close()


# ─── Retry helper ──────────────────────────────────────────────────


class _CountingFetcher:
    """Fake fetcher that fails N times then succeeds."""

    def __init__(self, fail_times: int, error: Exception) -> None:
        self.fail_times = fail_times
        self.error = error
        self.calls = 0

    async def get(self, url: str):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise self.error
        from app.scraper.client import FetchResult
        return FetchResult(200, "<html>ok</html>", url, 0.001)


@pytest.mark.asyncio
async def test_retry_succeeds_after_transient_failure():
    f = _CountingFetcher(2, UpstreamBlocked("https://x"))
    result = await fetch_with_retry(f, "https://x", max_retries=3, base_delay=0.01, max_delay=0.05)
    assert result.status == 200
    assert f.calls == 3  # 2 failures + 1 success


@pytest.mark.asyncio
async def test_retry_does_not_retry_non_retryable():
    """A 404 is non-retryable — it should propagate immediately."""
    f = _CountingFetcher(2, UpstreamNotFound("https://x"))
    with pytest.raises(UpstreamNotFound):
        await fetch_with_retry(f, "https://x", max_retries=3, base_delay=0.01)
    assert f.calls == 1  # Only the initial attempt.


@pytest.mark.asyncio
async def test_retry_gives_up_after_max():
    f = _CountingFetcher(99, UpstreamUnavailable(500, "https://x"))
    with pytest.raises(UpstreamUnavailable):
        await fetch_with_retry(f, "https://x", max_retries=2, base_delay=0.01, max_delay=0.05)
    assert f.calls == 3  # max_retries=2 → 3 total attempts
