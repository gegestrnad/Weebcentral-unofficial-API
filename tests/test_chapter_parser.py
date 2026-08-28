"""Regression tests for the chapter-list parser."""
from __future__ import annotations

from app.scraper.chapters import parse_chapters_html


def test_chapters_returns_200_plus(chapters_html: str):
    chapters = parse_chapters_html(chapters_html)
    # Solo Leveling has well over 200 chapters upstream.
    assert len(chapters) >= 200


def test_chapters_first_entry_fields(chapters_html: str):
    chapters = parse_chapters_html(chapters_html)
    c = chapters[0]
    # First chapter in upstream order is Chapter 200.
    assert c.id == "01J76XZ666GREP4DQDKEP1YDZG"
    assert c.number == 200.0
    assert c.title == "Chapter 200"
    assert c.url == "https://weebcentral.com/chapters/01J76XZ666GREP4DQDKEP1YDZG"
    assert c.published_at == "2024-09-07T17:04:15.717Z"
    assert c.official is True


def test_chapters_second_entry_fields(chapters_html: str):
    chapters = parse_chapters_html(chapters_html)
    c = chapters[1]
    assert c.id == "01J76XZ6614Z72ZP8CDK0PV0V3"
    assert c.number == 199.0
    assert c.title == "Chapter 199"
    assert c.published_at == "2024-09-07T17:04:15.717Z"


def test_chapters_dedup(chapters_html: str):
    chapters = parse_chapters_html(chapters_html)
    ids = [c.id for c in chapters]
    assert len(ids) == len(set(ids))


def test_chapters_empty_html():
    assert parse_chapters_html("") == []


def test_chapters_decimal_number():
    """Chapters like 'Chapter 12.5' should parse to 12.5."""
    html = """
    <div class="flex items-center">
      <a href="/chapters/01ABC" class="hover:bg-base-300 flex-1 flex items-center p-2">
        <span class="grow flex items-center gap-2"><span>Chapter 12.5</span></span>
        <time datetime="2024-01-01T00:00:00Z">2024-01-01T00:00:00Z</time>
      </a>
    </div>
    """
    chapters = parse_chapters_html(html)
    assert len(chapters) == 1
    assert chapters[0].number == 12.5


def test_chapters_title_with_suffix():
    """Chapters like 'Chapter 200: Epilogue' should still parse to 200.0."""
    html = """
    <div class="flex items-center">
      <a href="/chapters/01ABC" class="hover:bg-base-300 flex-1 flex items-center p-2">
        <span class="grow flex items-center gap-2"><span>Chapter 200: Epilogue</span></span>
      </a>
    </div>
    """
    chapters = parse_chapters_html(html)
    assert len(chapters) == 1
    assert chapters[0].number == 200.0
    assert chapters[0].title == "Chapter 200: Epilogue"


def test_chapters_unofficial_no_badge():
    """A chapter without the official-badge image should have official=False."""
    html = """
    <div class="flex items-center">
      <a href="/chapters/01ABC" class="hover:bg-base-300 flex-1 flex items-center p-2">
        <span class="grow flex items-center gap-2"><span>Chapter 1</span></span>
      </a>
    </div>
    """
    chapters = parse_chapters_html(html)
    assert len(chapters) == 1
    assert chapters[0].official is False
