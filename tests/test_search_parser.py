"""Regression tests for the search-result parser.

These verify normalized output, not DOM selectors — so a minor upstream
class-name change should still pass as long as the semantic structure
(`<article>` with `<a href="/series/{id}">` and `<img alt="... cover">`)
is preserved.
"""
from __future__ import annotations

from app.scraper.search import parse_search_html


def test_search_returns_three_results(search_html: str):
    results = parse_search_html(search_html)
    assert len(results) == 3


def test_search_first_result_fields(search_html: str):
    results = parse_search_html(search_html)
    r = results[0]
    assert r.id == "01J76XYCPSY3C4BNPBRY8JMCBE"
    assert r.title == "Solo Leveling"
    assert r.slug == "Solo-Leveling"
    assert r.url == "https://weebcentral.com/series/01J76XYCPSY3C4BNPBRY8JMCBE/Solo-Leveling"
    assert r.cover_url == "https://temp.compsci88.com/cover/fallback/01J76XYCPSY3C4BNPBRY8JMCBE.jpg"
    assert r.type == "Manhwa"
    assert r.official_translation is True
    assert r.anime_adaptation is True


def test_search_second_result_fields(search_html: str):
    """The 'Solo Leveling (Volume)' entry — also has Anime Adaptation badge upstream."""
    results = parse_search_html(search_html)
    r = results[1]
    assert r.id == "01J76XYEJVJ5H6AXPYWS4G0CFV"
    assert r.title == "Solo Leveling (Volume)"
    assert r.official_translation is True
    assert r.anime_adaptation is True


def test_search_third_result_fields(search_html: str):
    """The 'Solo Leveling: Ragnarok' entry."""
    results = parse_search_html(search_html)
    r = results[2]
    assert r.id == "01J76XYHERFDX1V9X4A032QT6B"
    assert r.title == "Solo Leveling: Ragnarok"
    assert r.type == "Manhwa"
    assert r.anime_adaptation is False


def test_search_empty_html():
    """An empty response yields no results."""
    assert parse_search_html("") == []
    assert parse_search_html("<html><body></body></html>") == []


def test_search_dedup_identical_ids():
    """If upstream returns the same series twice, we keep only the first."""
    html = """
    <article class="bg-base-300">
      <a href="https://weebcentral.com/series/01J76XXX/Some-Title">
        <img alt="Some Title cover" src="https://temp.compsci88.com/cover/fallback/01J76XXX.jpg">
      </a>
    </article>
    <article class="bg-base-300">
      <a href="https://weebcentral.com/series/01J76XXX/Dup-Entry">
        <img alt="Dup Entry cover" src="https://temp.compsci88.com/cover/fallback/01J76XXX.jpg">
      </a>
    </article>
    """
    results = parse_search_html(html)
    assert len(results) == 1
    assert results[0].id == "01J76XXX"
