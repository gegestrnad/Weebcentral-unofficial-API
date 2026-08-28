"""End-to-end API tests with a mocked upstream fetcher.

These tests bypass SQLite (CACHE_ENABLED=false) and inject a stub fetcher
that returns pre-recorded HTML, so they verify the full request flow
without touching the network.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.cache import reset_singletons
from app.config import Settings
from app.main import create_app
from app.scraper.client import FetchResult

FIXTURES = Path(__file__).parent / "fixtures"


class StubFetcher:
    """Returns canned HTML for known URLs. Raises for unexpected URLs.

    Route matching is by substring. Routes are evaluated in descending
    length order so that more specific patterns (e.g. `/full-chapter-list`)
    win over their shorter parents (e.g. `/series/{id}`).
    """

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._routes: dict[str, str] = {}

    def route(self, url_substring: str, body: str) -> None:
        self._routes[url_substring] = body

    async def get(self, url: str) -> FetchResult:
        self.calls.append(url)
        # Sort by descending substring length so the most specific route wins.
        for sub in sorted(self._routes.keys(), key=len, reverse=True):
            if sub in url:
                return FetchResult(200, self._routes[sub], url, 0.001)
        raise FileNotFoundError(f"no stub for {url}")


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings with cache disabled and a temp DB path."""
    s = Settings(
        cache_enabled=False,
        cache_db_path=str(tmp_path / "cache.db"),
        rate_limit_per_minute=1000,
        upstream_max_retries=0,
    )
    return s


@pytest.fixture
def stub_fetcher() -> StubFetcher:
    sf = StubFetcher()
    sf.route("/search/data", (FIXTURES / "search/solo_leveling.html").read_text("utf-8"))
    # Match both the bare /series/{id} form (used by the series service)
    # and the canonical /series/{id}/{slug} form (used elsewhere).
    sf.route("/series/01J76XYCPSY3C4BNPBRY8JMCBE",
             (FIXTURES / "series/solo_leveling.html").read_text("utf-8"))
    sf.route("/series/01J76XYCPSY3C4BNPBRY8JMCBE/full-chapter-list",
             (FIXTURES / "chapters/solo_leveling.html").read_text("utf-8"))
    return sf


@pytest.fixture
def app(settings, stub_fetcher):
    # Important: reset singleton services/cache before each test so the stub fetcher
    # actually gets wired into the service instances.
    reset_singletons()
    application = create_app(settings)
    # Pre-create the services with our stub fetcher.
    from app.services.chapter_service import ChapterService
    from app.services.search_service import SearchService
    from app.services.series_service import SeriesService

    application.state.search_service = SearchService(settings, fetcher=stub_fetcher)
    application.state.series_service = SeriesService(settings, fetcher=stub_fetcher)
    application.state.chapter_service = ChapterService(settings, fetcher=stub_fetcher)
    return application


@pytest.fixture
def client(app):
    return TestClient(app)


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["upstream"] == "https://weebcentral.com"
    # Cache is disabled in the test settings fixture.
    assert body["cache"] == "disabled"


def test_search(client, stub_fetcher):
    r = client.get("/api/v1/search", params={"q": "solo leveling"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["query"] == "solo leveling"
    assert len(body["results"]) == 3
    assert body["results"][0]["id"] == "01J76XYCPSY3C4BNPBRY8JMCBE"
    assert body["results"][0]["title"] == "Solo Leveling"
    # Verify the upstream search endpoint was actually hit.
    assert any("/search/data" in url for url in stub_fetcher.calls)


def test_search_empty_query_returns_400(client):
    r = client.get("/api/v1/search", params={"q": ""})
    assert r.status_code == 400


def test_series_metadata(client):
    r = client.get("/api/v1/series/01J76XYCPSY3C4BNPBRY8JMCBE")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == "01J76XYCPSY3C4BNPBRY8JMCBE"
    assert body["title"] == "Solo Leveling"
    assert body["type"] == "manhwa"
    assert body["status"] == "complete"
    assert body["release_year"] == 2018
    assert body["official_translation"] is True
    assert body["anime_adaptation"] is True
    assert body["adult_content"] is False
    assert "GEE So-Lyung" in body["authors"]
    assert "Action" in body["genres"]
    assert body["cover"]["url"].endswith("01J76XYCPSY3C4BNPBRY8JMCBE.jpg")
    assert len(body["related_series"]) == 2
    assert len(body["recommendations"]) >= 6
    assert body["source"]["site"] == "weebcentral"
    assert body["source"]["cache"] == "miss"


def test_series_invalid_id_returns_400(client):
    # Has a '/' so it can't match the path-parameter pattern, but TestClient
    # may URL-encode it. Use a clearly invalid id instead.
    r = client.get("/api/v1/series/!!!invalid")
    assert r.status_code in (400, 404)


def test_chapters(client):
    r = client.get("/api/v1/series/01J76XYCPSY3C4BNPBRY8JMCBE/chapters")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["series_id"] == "01J76XYCPSY3C4BNPBRY8JMCBE"
    assert len(body["chapters"]) >= 200
    c = body["chapters"][0]
    assert c["id"] == "01J76XZ666GREP4DQDKEP1YDZG"
    assert c["number"] == 200.0
    assert c["title"] == "Chapter 200"
    assert c["url"] == "https://weebcentral.com/chapters/01J76XZ666GREP4DQDKEP1YDZG"
    assert c["published_at"] == "2024-09-07T17:04:15.717Z"


def test_chapters_with_limit_and_offset(client):
    r = client.get(
        "/api/v1/series/01J76XYCPSY3C4BNPBRY8JMCBE/chapters",
        params={"limit": 5, "offset": 10},
    )
    assert r.status_code == 200
    assert len(r.json()["chapters"]) == 5


def test_resolve(client):
    r = client.get("/api/v1/series/resolve", params={"q": "solo leveling"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["match"] is not None
    assert body["match"]["id"] == "01J76XYCPSY3C4BNPBRY8JMCBE"
    assert body["match"]["title"] == "Solo Leveling"
    assert body["match"]["score"] == 100


def test_resolve_no_match(client, stub_fetcher):
    """When the query doesn't match any candidate strongly, match should be null."""
    # Replace the stub body with results that don't match the query.
    stub_fetcher._routes.clear()
    stub_fetcher.route("/search/data", """
    <article class="bg-base-300">
      <a href="https://weebcentral.com/series/01DIFFERENT/Berserk">
        <img alt="Berserk cover" src="https://temp.compsci88.com/cover/fallback/01DIFFERENT.jpg">
      </a>
    </article>
    """)
    r = client.get("/api/v1/series/resolve", params={"q": "nonexistent manga title xyz"})
    assert r.status_code == 200
    body = r.json()
    # The score will be very low → match should be None (threshold=60 default).
    # `response_model_exclude_none=True` omits the `match` key entirely.
    assert body.get("match") is None
