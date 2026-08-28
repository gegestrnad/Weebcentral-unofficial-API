"""Chapter-list parser for WeebCentral `/series/{id}/full-chapter-list`.

Upstream returns a flat fragment of `<div class="flex items-center">` rows,
each containing one `<a href="/chapters/{chapter_id}">` with chapter title
and a `<time datetime="ISO-8601">` publication timestamp.
"""
from __future__ import annotations

import re

from selectolax.parser import Node

from app.models import Chapter
from app.scraper.client import build_chapter_url
from app.scraper.parsers import (
    clean_text,
    parse_chapter_number,
    parse_html,
)

# Each chapter row is a top-level <div class="flex items-center">.
_ROW_SELECTOR = "div.flex.items-center"
_CHAPTER_HREF_RE = re.compile(r"^/chapters/([^/?#]+)$")

# Heuristic: official chapters include the chapter-badge-official.svg image.
_OFFICIAL_BADGE_RE = re.compile(r"chapter-badge-official\.svg", re.IGNORECASE)


def parse_chapters_html(
    html: str,
    *,
    base_url: str = "https://weebcentral.com",
) -> list[Chapter]:
    """Parse the `full-chapter-list` HTML into a list of `Chapter` objects.

    Preserves upstream ordering (typically newest-first).
    Returns an empty list if no chapter rows are found.
    """
    doc = parse_html(html)
    chapters: list[Chapter] = []
    seen_ids: set[str] = set()

    for row in doc.css(_ROW_SELECTOR):
        ch = _parse_row(row, base_url=base_url)
        if ch is None or ch.id in seen_ids:
            continue
        seen_ids.add(ch.id)
        chapters.append(ch)

    return chapters


def _parse_row(row: Node, *, base_url: str) -> Chapter | None:
    """Extract one Chapter from a `<div class="flex items-center">` row."""
    a = row.css_first("a[href*='/chapters/']")
    if a is None:
        return None

    href = a.attributes.get("href", "") or ""
    m = _CHAPTER_HREF_RE.match(href)
    if not m:
        # Some upstreams might emit absolute URLs; tolerate that.
        m = re.search(r"/chapters/([^/?#]+)", href)
        if not m:
            return None
    chapter_id = m.group(1)
    canonical_url = build_chapter_url(base_url, chapter_id)

    # Chapter title: the first inner <span> under <span class="grow ...">.
    # Use `span > span` to skip span_grow itself — selectolax's css() includes
    # self when it matches the selector, so `css_first("span")` would return
    # span_grow instead of the title span.
    title: str | None = None
    span_grow = a.css_first("span.grow")
    if span_grow is not None:
        # The title is a direct child <span> of span_grow.
        first_span = span_grow.css_first("span > span")
        if first_span is not None:
            # `deep=False` returns only the text directly inside this <span>,
            # excluding text from nested <span> siblings (e.g. "Last Read").
            try:
                title = clean_text(first_span.text(deep=False))
            except TypeError:
                # Older selectolax fallback.
                from app.scraper.parsers import direct_text

                title = clean_text(direct_text(first_span))
    if not title:
        # Fallback: regex-extract the first "Chapter N" pattern from the <a>'s text.
        full_text = clean_text(a.text()) or ""
        m = re.search(r"(Chapter\s+\S+)", full_text, re.IGNORECASE)
        title = m.group(1) if m else (full_text or None)

    number = parse_chapter_number(title)

    # Publication timestamp — preserved verbatim from the <time> tag.
    published_at: str | None = None
    time_el = a.css_first("time")
    if time_el is not None:
        # Prefer the machine-readable `datetime` attribute.
        published_at = time_el.attributes.get("datetime") or clean_text(time_el.text())

    # Official flag: true if an official-badge image is present in the row.
    official = False
    for img in row.css("img"):
        src = img.attributes.get("src", "") or ""
        if _OFFICIAL_BADGE_RE.search(src):
            official = True
            break

    return Chapter(
        id=chapter_id,
        number=number,
        title=title,
        url=canonical_url,
        published_at=published_at,
        official=official,
    )
