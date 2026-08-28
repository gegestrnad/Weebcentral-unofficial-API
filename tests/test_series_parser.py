"""Regression tests for the series-page parser."""
from __future__ import annotations

from datetime import datetime, timezone

from app.scraper.series import parse_series_html


def _parse(html: str, **kw):
    return parse_series_html(
        html,
        series_id="01J76XYCPSY3C4BNPBRY8JMCBE",
        base_url="https://weebcentral.com",
        parser_version="1.0.0",
        fetched_at=datetime(2026, 8, 27, tzinfo=timezone.utc),
        **kw,
    )


def test_series_title_and_url(series_html: str):
    s = _parse(series_html)
    assert s.title == "Solo Leveling"
    assert s.id == "01J76XYCPSY3C4BNPBRY8JMCBE"
    assert s.url == "https://weebcentral.com/series/01J76XYCPSY3C4BNPBRY8JMCBE"


def test_series_authors(series_html: str):
    s = _parse(series_html)
    assert s.authors == ["GEE So-Lyung", "JANG Sung-Lak", "Redice Studio"]


def test_series_genres(series_html: str):
    s = _parse(series_html)
    assert s.genres == ["Action", "Adventure", "Fantasy", "Shounen"]


def test_series_type_and_status(series_html: str):
    s = _parse(series_html)
    assert s.type.value == "manhwa"
    assert s.status.value == "complete"
    # Source values retained for debugging.
    assert s.source_type == "Manhwa"
    assert s.source_status == "Complete"


def test_series_release_year(series_html: str):
    s = _parse(series_html)
    assert s.release_year == 2018


def test_series_boolean_flags(series_html: str):
    s = _parse(series_html)
    assert s.official_translation is True
    assert s.anime_adaptation is True
    assert s.adult_content is False


def test_series_description_present(series_html: str):
    s = _parse(series_html)
    assert s.description is not None
    assert "Jinwoo Sung" in s.description
    assert len(s.description) > 100


def test_series_alternative_titles(series_html: str):
    s = _parse(series_html)
    assert "Only I level up" in s.alternative_titles


def test_series_cover_url(series_html: str):
    s = _parse(series_html)
    assert s.cover is not None
    assert s.cover["url"] == "https://temp.compsci88.com/cover/fallback/01J76XYCPSY3C4BNPBRY8JMCBE.jpg"


def test_series_related_series(series_html: str):
    """Related Series(s) — links with trailing (Relation) annotation."""
    s = _parse(series_html)
    assert len(s.related_series) == 2

    by_id = {r.id: r for r in s.related_series}
    # Solo Leveling (Volume) — Alternate Story
    vol = by_id["01J76XYEJVJ5H6AXPYWS4G0CFV"]
    assert vol.title == "Solo Leveling (Volume)"
    assert vol.relation == "Alternate Story"
    assert vol.url == "https://weebcentral.com/series/01J76XYEJVJ5H6AXPYWS4G0CFV"

    # Solo Leveling: Ragnarok — Sequel
    rag = by_id["01J76XYHERFDX1V9X4A032QT6B"]
    assert rag.title == "Solo Leveling: Ragnarok"
    assert rag.relation == "Sequel"


def test_series_recommendations(series_html: str):
    s = _parse(series_html)
    assert len(s.recommendations) >= 6
    titles = {r.title for r in s.recommendations}
    assert "Rokka Braves of the Six Flowers" in titles
    assert "White Epic" in titles
    assert all(r.relation == "Recommendation" for r in s.recommendations)


def test_series_parser_version_and_fetched_at(series_html: str):
    s = _parse(series_html)
    assert s.parser_version == "1.0.0"
    assert s.fetched_at == datetime(2026, 8, 27, tzinfo=timezone.utc)


def test_series_handles_missing_fields():
    """A page missing optional fields should parse without errors."""
    html = """
    <html><body>
      <h1>Lonely Series</h1>
      <ul>
        <li><strong>Type</strong> <a>Manga</a></li>
        <li><strong>Status</strong> Ongoing</li>
      </ul>
    </body></html>
    """
    s = _parse(html)
    assert s.title == "Lonely Series"
    assert s.type.value == "manga"
    assert s.status.value == "ongoing"
    assert s.authors == []
    assert s.alternative_titles == []
    assert s.genres == []
    assert s.release_year is None
    assert s.official_translation is False
    assert s.description is None
    assert s.related_series == []
    assert s.recommendations == []
    assert s.cover is None


def test_series_handles_unknown_type():
    """If upstream introduces a new Type value, we fall back to 'unknown'."""
    html = """
    <html><body>
      <h1>X</h1>
      <ul><li><strong>Type</strong> <a>Webtoon</a></li></ul>
    </body></html>
    """
    s = _parse(html)
    assert s.type.value == "unknown"
    assert s.source_type == "Webtoon"
