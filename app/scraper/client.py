"""Upstream HTTP client + error classification.

Public surface:
- `Fetcher` (abstract async interface)
- `DirectHTTPFetcher` (default httpx-based implementation)
- `FetchError`, `UpstreamBlocked`, `UpstreamNotFound`, `UpstreamRateLimited`,
  `UpstreamUnavailable`, `UpstreamTimeout` (typed error hierarchy)
- `fetch_with_retry` (helper that wraps a fetcher with bounded retry+backoff)

Design notes (plan §11, §12):
- Realistic browser headers
- Connection pooling via a single httpx.AsyncClient
- Bounded retries with exponential backoff (no infinite loops)
- Error classification that the API layer can translate to HTTP statuses
- A `Fetcher` Protocol so a future BrowserFetcher can plug in without
  touching the service layer.
"""
from __future__ import annotations

import asyncio
import logging
import random
from typing import Any, Protocol, runtime_checkable

import httpx

from app.config import Settings

log = logging.getLogger(__name__)

# Headers that imitate a desktop browser. WeebCentral's frontend is a
# Tailwind/DaisyUI static site; mimicking a real browser's Accept headers
# dramatically reduces the chance of being served a challenge page.
DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "Referer": "https://weebcentral.com/",
}


# ─── Error hierarchy ────────────────────────────────────────────────


class FetchError(Exception):
    """Base class for all upstream fetch failures.

    Carries enough context for the API layer to translate to an HTTP status
    without exposing internal stack traces to clients.
    """

    def __init__(
        self,
        message: str,
        *,
        url: str | None = None,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.url = url
        self.status_code = status_code
        self.retryable = retryable


class UpstreamBlocked(FetchError):
    """403 — anti-bot challenge or IP block."""

    def __init__(self, url: str | None = None) -> None:
        super().__init__(
            "WeebCentral temporarily rejected the request.",
            url=url,
            status_code=403,
            retryable=True,
        )


class UpstreamNotFound(FetchError):
    """404 — series or chapter does not exist upstream."""

    def __init__(self, url: str | None = None) -> None:
        super().__init__(
            "Upstream resource was not found.",
            url=url,
            status_code=404,
            retryable=False,
        )


class UpstreamRateLimited(FetchError):
    """429 — upstream is throttling us."""

    def __init__(self, url: str | None = None) -> None:
        super().__init__(
            "WeebCentral rate-limited the request.",
            url=url,
            status_code=429,
            retryable=True,
        )


class UpstreamUnavailable(FetchError):
    """5xx — upstream is broken."""

    def __init__(self, status: int, url: str | None = None) -> None:
        super().__init__(
            f"WeebCentral returned an upstream error (HTTP {status}).",
            url=url,
            status_code=status,
            retryable=True,
        )


class UpstreamTimeout(FetchError):
    """Connect / read / write timeout."""

    def __init__(self, url: str | None = None) -> None:
        super().__init__(
            "Upstream request timed out.",
            url=url,
            status_code=504,
            retryable=True,
        )


# ─── Fetcher protocol + default implementation ──────────────────────


@runtime_checkable
class Fetcher(Protocol):
    """Async fetcher interface. Returns (status, body, final_url)."""

    async def get(self, url: str) -> FetchResult:
        ...


class FetchResult:
    """Lightweight fetch outcome container."""

    __slots__ = ("body", "elapsed", "status", "url")

    def __init__(self, status: int, body: str, url: str, elapsed: float) -> None:
        self.status = status
        self.body = body
        self.url = url
        self.elapsed = elapsed


class DirectHTTPFetcher:
    """httpx-based fetcher with realistic headers, pooling, and bounded retries.

    The same instance can be reused across requests — `httpx.AsyncClient` is
    designed to be long-lived for connection reuse. Call `close()` on shutdown.
    """

    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=settings.upstream_timeout,
                read=settings.upstream_timeout,
                write=settings.upstream_timeout,
                pool=settings.upstream_timeout,
            ),
            headers=dict(DEFAULT_HEADERS),
            follow_redirects=True,
            http2=False,  # weebcentral.com is behind Cloudflare; http/1.1 is the safer default
        )
        self._sem = asyncio.Semaphore(settings.upstream_max_concurrency)

    async def close(self) -> None:
        await self._client.aclose()

    async def get(self, url: str) -> FetchResult:
        """Fetch `url`, classify the response, and raise typed errors on failure.

        Does NOT do its own retry — `fetch_with_retry` is responsible for that.
        """
        async with self._sem:
            try:
                resp = await self._client.get(url)
            except httpx.TimeoutException as e:
                raise UpstreamTimeout(url=url) from e
            except httpx.HTTPError as e:
                # Network errors, DNS failures, connection reset, etc.
                raise FetchError(
                    f"Network error fetching upstream: {e!s}",
                    url=url,
                    status_code=502,
                    retryable=True,
                ) from e

        status = resp.status_code
        if status == 200:
            # Detect Cloudflare-style challenge pages that are served with
            # HTTP 200 but contain no real content. (Plan §18: treat blocking
            # as an operational failure state.)
            body_text = resp.text or ""
            if _looks_like_challenge(body_text):
                log.warning("upstream returned 200 but body looks like an anti-bot challenge page")
                raise UpstreamBlocked(url=url)
            return FetchResult(
                status=status,
                body=body_text,
                url=str(resp.url),
                elapsed=_safe_elapsed(resp),
            )
        if status == 403:
            raise UpstreamBlocked(url=url)
        if status == 404:
            raise UpstreamNotFound(url=url)
        if status == 429:
            raise UpstreamRateLimited(url=url)
        if 500 <= status < 600:
            raise UpstreamUnavailable(status=status, url=url)
        # Any other status — treat as a generic transient failure.
        raise FetchError(
            f"Unexpected upstream status {status}",
            url=url,
            status_code=status,
            retryable=True,
        )


# ─── Retry helper ───────────────────────────────────────────────────


async def fetch_with_retry(
    fetcher: Fetcher,
    url: str,
    *,
    max_retries: int,
    base_delay: float = 0.75,
    max_delay: float = 8.0,
    jitter: float = 0.25,
) -> FetchResult:
    """Fetch with exponential backoff on retryable errors.

    Backoff: `min(max_delay, base_delay * 2**attempt) * (1 ± jitter)`.
    Non-retryable errors (404, validation) propagate immediately.
    """
    last_err: FetchError | None = None
    for attempt in range(max_retries + 1):
        try:
            return await fetcher.get(url)
        except FetchError as e:
            last_err = e
            if not e.retryable or attempt >= max_retries:
                raise
            delay = min(max_delay, base_delay * (2**attempt))
            delay *= 1.0 + random.uniform(-jitter, jitter)
            log.warning(
                "upstream fetch attempt %d/%d failed (%s); retrying in %.2fs",
                attempt + 1,
                max_retries + 1,
                type(e).__name__,
                delay,
            )
            await asyncio.sleep(delay)
    # Should be unreachable, but make mypy happy.
    assert last_err is not None
    raise last_err


# ─── URL builder (single source of truth) ────────────────────────────


def build_search_url(base_url: str, params: dict[str, Any]) -> str:
    """Build a `/search/data` URL. Only known-safe params are forwarded upstream."""
    return httpx.URL(f"{base_url.rstrip('/')}/search/data").copy_with(params=params).__str__()


def build_series_url(base_url: str, series_id: str, slug: str | None = None) -> str:
    """Build a canonical `/series/{id}[/slug]` URL."""
    path = f"/series/{series_id}"
    if slug:
        path = f"{path}/{slug}"
    return f"{base_url.rstrip('/')}{path}"


def build_chapter_list_url(base_url: str, series_id: str) -> str:
    return f"{base_url.rstrip('/')}/series/{series_id}/full-chapter-list"


def build_chapter_url(base_url: str, chapter_id: str) -> str:
    return f"{base_url.rstrip('/')}/chapters/{chapter_id}"


# ─── Challenge-page detection ───────────────────────────────────────

# Markers seen in Cloudflare's "Just a moment..." interstitial and other
# anti-bot challenge pages. We check these to convert 200-with-challenge
# responses into UpstreamBlocked errors so the API returns a 503 instead
# of an empty result set.
_CHALLENGE_MARKERS = (
    "Just a moment...",
    "challenge-platform",
    "cf-browser-verification",
    "cf_chl_opt",
    "/cdn-cgi/challenge-platform/",
    "Checking your browser before accessing",
    "Please enable Cookies and reload the page",
)


def _looks_like_challenge(body: str) -> bool:
    """Heuristic: does this response body look like an anti-bot challenge page?

    We only check the first ~10 KB of the body for performance — challenge
    markers are always near the top of the HTML.
    """
    if not body:
        return False
    head = body[:10240]
    return any(marker in head for marker in _CHALLENGE_MARKERS)


def _safe_elapsed(resp: httpx.Response) -> float:
    """Return resp.elapsed in seconds, or 0.0 if not available.

    `resp.elapsed` is only populated after a real network round-trip; mocked
    transports (used in tests) raise RuntimeError if accessed before the
    response is read or closed.
    """
    try:
        return resp.elapsed.total_seconds()
    except (RuntimeError, AttributeError):
        return 0.0
