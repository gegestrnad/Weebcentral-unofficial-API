"""Series-page parser for WeebCentral `/series/{id}/{slug}`.

Targets the `<li><strong>Label</strong> value</li>` rows that hold every
metadata field. See `recon-notes.md` for the full label inventory.

Value layout observed upstream:
- `Author(s)` / `Tags(s)` — multiple `<a>` links inline
- `Type` / `Status` — single `<a>` link
- `Released` — plain text following the strong
- `Official Translation` / `Anime Adaptation` / `Adult Content` — Yes/No in a single `<a>`
- `Description` — long plain text following the strong
- `Associated Name(s)` — `<ul><li>...</li></ul>` list
- `Related Series(s)` — `<ul><li><a>Title</a><span>(Relation)</span></li></ul>` list
- `Recommendations` — `<section><h2>Recommendations</h2>...<a>...</a>...</section>`
"""
from __future__ import annotations

from datetime import datetime, timezone

from selectolax.parser import HTMLParser

from app.models import (
    RelatedSeries,
    SeriesMetadata,
    SeriesStatus,
    SeriesType,
)
from app.scraper.client import build_series_url
from app.scraper.parsers import (
    clean_text,
    extract_series_id_from_url,
    extract_slug_from_url,
    extract_year,
    find_strong_label,
    get_label_parent,
    list_items,
    normalize_status,
    normalize_type,
    parse_html,
    parse_relation_from_text,
    split_associated_names,
    text_after_strong,
    value_links,
    yes_no_to_bool,
)


def parse_series_html(
    html: str,
    *,
    series_id: str,
    base_url: str = "https://weebcentral.com",
    parser_version: str = "1.0.0",
    fetched_at: datetime | None = None,
) -> SeriesMetadata:
    """Parse a WeebCentral series page into a `SeriesMetadata`.

    `series_id` is taken from the request URL rather than scraped from the
    page, because the page itself doesn't echo it back anywhere stable.
    """
    doc = parse_html(html)
    if fetched_at is None:
        fetched_at = datetime.now(timezone.utc)

    # ── Title ────────────────────────────────────────────────────
    title = "(untitled)"
    h1 = doc.css_first("h1")
    if h1 is not None:
        t = clean_text(h1.text())
        if t:
            title = t

    # ── Authors ──────────────────────────────────────────────────
    authors: list[str] = []
    s = find_strong_label(doc, "Author(s)")
    if s is not None:
        parent = get_label_parent(s)
        if parent is not None:
            for a in value_links(parent):
                t = clean_text(a.text())
                if t:
                    authors.append(t)

    # ── Tags / Genres ────────────────────────────────────────────
    genres: list[str] = []
    s = find_strong_label(doc, "Tags(s)")
    if s is not None:
        parent = get_label_parent(s)
        if parent is not None:
            for a in value_links(parent):
                t = clean_text(a.text())
                if t:
                    genres.append(t)

    # ── Type ─────────────────────────────────────────────────────
    type_raw: str | None = None
    s = find_strong_label(doc, "Type")
    if s is not None:
        parent = get_label_parent(s)
        if parent is not None:
            links = value_links(parent)
            type_raw = clean_text(links[0].text()) if links else clean_text(text_after_strong(s))
    type_value = SeriesType(normalize_type(type_raw))

    # ── Status ───────────────────────────────────────────────────
    status_raw: str | None = None
    s = find_strong_label(doc, "Status")
    if s is not None:
        parent = get_label_parent(s)
        if parent is not None:
            links = value_links(parent)
            status_raw = clean_text(links[0].text()) if links else clean_text(text_after_strong(s))
    status_value = SeriesStatus(normalize_status(status_raw))

    # ── Release year ─────────────────────────────────────────────
    release_year: int | None = None
    s = find_strong_label(doc, "Released")
    if s is not None:
        release_year = extract_year(text_after_strong(s))

    # ── Boolean flags ───────────────────────────────────────────
    official_translation = _bool_field(doc, "Official Translation")
    anime_adaptation = _bool_field(doc, "Anime Adaptation")
    adult_content = _bool_field(doc, "Adult Content")

    # ── Description ──────────────────────────────────────────────
    description: str | None = None
    s = find_strong_label(doc, "Description")
    if s is not None:
        description = clean_text(text_after_strong(s))

    # ── Alternative titles (list of <li>) ────────────────────────
    alt_titles: list[str] = []
    s = find_strong_label(doc, "Associated Name(s)")
    if s is not None:
        parent = get_label_parent(s)
        if parent is not None:
            # Each alternative title is in a <li>.
            li_items = list_items(parent)
            if li_items:
                for li in li_items:
                    t = clean_text(li.text())
                    if t:
                        alt_titles.append(t)
            else:
                # Fallback: plain text after the label.
                alt_titles = split_associated_names(text_after_strong(s))

    # ── Related series (each <li> has <a> + <span>(Relation)</span>) ──
    related_series: list[RelatedSeries] = []
    s = find_strong_label(doc, "Related Series(s)")
    if s is not None:
        parent = get_label_parent(s)
        if parent is not None:
            for li in list_items(parent):
                a_el = li.css_first("a[href*='/series/']")
                if a_el is None:
                    continue
                href = a_el.attributes.get("href", "") or ""
                rid = extract_series_id_from_url(href) or ""
                if not rid:
                    continue
                link_title = clean_text(a_el.text()) or "(untitled)"
                # Look for a sibling <span>(Relation)</span> in the same <li>.
                relation: str | None = None
                for span in li.css("span"):
                    span_text = clean_text(span.text())
                    if span_text and span_text.startswith("(") and span_text.endswith(")"):
                        relation = parse_relation_from_text(span_text)
                        if relation:
                            break
                related_series.append(
                    RelatedSeries(
                        id=rid,
                        title=link_title,
                        slug=extract_slug_from_url(href),
                        url=_absolute_or_canonical(href, rid, base_url),
                        relation=relation,
                    )
                )

    # ── Recommendations ─────────────────────────────────────────
    recommendations: list[RelatedSeries] = []
    for sec in doc.css("section"):
        h = sec.css_first("h2")
        if h is None:
            continue
        if (h.text() or "").strip().lower() != "recommendations":
            continue
        for a in sec.css("a[href*='/series/']"):
            href = a.attributes.get("href", "") or ""
            rid = extract_series_id_from_url(href) or ""
            if not rid:
                continue
            recommendations.append(
                RelatedSeries(
                    id=rid,
                    title=clean_text(a.text()) or "(untitled)",
                    slug=extract_slug_from_url(href),
                    url=_absolute_or_canonical(href, rid, base_url),
                    relation="Recommendation",
                )
            )
        break

    # ── Cover ────────────────────────────────────────────────────
    cover_url: str | None = None
    for img in doc.css("img"):
        alt = img.attributes.get("alt", "") or ""
        if alt.lower().endswith(" cover"):
            cover_url = img.attributes.get("src") or None
            if cover_url:
                break

    canonical_url = build_series_url(base_url, series_id, slug=None)

    return SeriesMetadata(
        id=series_id,
        title=title,
        url=canonical_url,
        slug=None,
        authors=authors,
        alternative_titles=alt_titles,
        genres=genres,
        type=type_value,
        status=status_value,
        release_year=release_year,
        official_translation=official_translation,
        anime_adaptation=anime_adaptation,
        adult_content=adult_content,
        description=description,
        related_series=related_series,
        recommendations=recommendations,
        cover={"url": cover_url} if cover_url else None,
        source_status=status_raw,
        source_type=type_raw,
        fetched_at=fetched_at,
        parser_version=parser_version,
    )


# ─── Helpers ────────────────────────────────────────────────────────


def _bool_field(doc: HTMLParser, label: str) -> bool:
    """Extract a Yes/No field by label. Defaults to False if missing or ambiguous."""
    s = find_strong_label(doc, label)
    if s is None:
        return False
    val = yes_no_to_bool(text_after_strong(s))
    return bool(val)


def _absolute_or_canonical(href: str, series_id: str, base_url: str) -> str:
    """Return an absolute series URL — accept upstream's relative or absolute href."""
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return build_series_url(base_url, series_id, slug=extract_slug_from_url(href))
