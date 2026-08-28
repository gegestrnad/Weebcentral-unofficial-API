"""Search-result parser for WeebCentral `/search/data`.

Input: HTML fragment containing `<article class="bg-base-300">` cards.
Output: list[SearchResult]
"""
from __future__ import annotations

from selectolax.parser import Node

from app.models import SearchResult
from app.scraper.client import build_series_url
from app.scraper.parsers import (
    clean_text,
    extract_series_id_from_url,
    extract_slug_from_url,
    parse_html,
)

# Article card container selector. Verified stable against recon fixture.
_RESULT_CARD_SELECTOR = "article.bg-base-300"


def parse_search_html(html: str, *, base_url: str = "https://weebcentral.com") -> list[SearchResult]:
    """Parse WeebCentral `/search/data` HTML into normalized search results.

    Returns an empty list if no result cards are found. Does not raise on
    partial data — missing fields become None / False.
    """
    doc = parse_html(html)
    results: list[SearchResult] = []
    seen_ids: set[str] = set()

    for art in doc.css(_RESULT_CARD_SELECTOR):
        hit = _parse_card(art, base_url=base_url)
        if hit is None or hit.id in seen_ids:
            continue
        seen_ids.add(hit.id)
        results.append(hit)

    return results


def _parse_card(art: Node, *, base_url: str) -> SearchResult | None:
    """Extract a single SearchResult from one `<article>` card."""
    # The series link is the first <a> whose href contains '/series/'
    a = None
    for cand in art.css("a"):
        href = cand.attributes.get("href", "") or ""
        if "/series/" in href:
            a = cand
            break
    if a is None:
        return None

    href = a.attributes.get("href", "") or ""
    series_id = extract_series_id_from_url(href)
    if not series_id:
        return None

    slug = extract_slug_from_url(href)
    canonical_url = build_series_url(base_url, series_id, slug)

    # Title — try <img alt> first (strips trailing " cover"), then fall back
    # to the truncating title div.
    title: str | None = None
    img = art.css_first("img")
    if img is not None:
        alt = img.attributes.get("alt") or ""
        alt = alt.strip()
        if alt.lower().endswith(" cover"):
            alt = alt[: -len(" cover")].rstrip()
        if alt:
            title = alt

    if not title:
        for div in art.css("div"):
            cls = div.attributes.get("class", "") or ""
            if "text-ellipsis" in cls and "truncate" in cls:
                t = clean_text(div.text())
                if t:
                    title = t
                break

    if not title:
        # Final fallback: any short text node inside the <a>.
        title = clean_text(a.text()) or "(untitled)"

    # Cover URL — prefer the fallback jpg src.
    cover_url: str | None = None
    if img is not None:
        cover_url = img.attributes.get("src") or None

    # Badges — `data-tip` attributes carry Type, Official, Anime flags.
    type_value: str | None = None
    official = False
    anime = False
    for tip in art.css("[data-tip]"):
        v = (tip.attributes.get("data-tip") or "").strip()
        if not v:
            continue
        low = v.lower()
        if low == "official translation":
            official = True
        elif low == "anime adaptation":
            anime = True
        elif low in {"manga", "manhwa", "manhua", "oel"} and type_value is None:
            # First non-flag badge is the series Type.
            type_value = v

    return SearchResult(
        id=series_id,
        title=title,
        slug=slug,
        url=canonical_url,
        cover_url=cover_url,
        type=type_value,
        official_translation=official,
        anime_adaptation=anime,
    )
