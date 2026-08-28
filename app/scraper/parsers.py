"""Shared low-level helpers for parsing WeebCentral HTML.

Design (plan §13): prefer label/heading → value relationships over brittle
positional CSS selectors. Every helper here returns the cleaned value or
`None`/empty list — never raises on a missing element.
"""
from __future__ import annotations

import re

from selectolax.parser import HTMLParser, Node

# Compile hot-path regexes once.
_WS_RE = re.compile(r"\s+")
_STRONG_TAG_RE = re.compile(r"<strong\b[^>]*>.*?</strong>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
_CHAPTER_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")
_TRAILING_RELATION_RE = re.compile(r"\s*\(([^()]*)\)\s*$")


def parse_html(html: str) -> HTMLParser:
    """Parse a raw HTML string into a selectolax tree."""
    return HTMLParser(html)


def text_or_none(node: Node | None) -> str | None:
    """Return trimmed text of `node`, or `None` if empty/missing."""
    if node is None:
        return None
    txt = node.text(strip=True)
    return txt or None


def clean_text(s: str | None) -> str | None:
    """Collapse whitespace, strip, return `None` for empty strings."""
    if s is None:
        return None
    cleaned = _WS_RE.sub(" ", s).strip()
    return cleaned or None


def find_strong_label(doc: HTMLParser, label_text: str) -> Node | None:
    """Find a `<strong>` whose text matches `label_text` (case-insensitive, trailing colon ignored).

    WeebCentral renders every metadata field as `<li><strong>Label</strong> value</li>`.
    Matching on the strong text rather than a positional selector makes us robust
    to upstream HTML reordering.
    """
    label_lower = label_text.lower().rstrip(":").strip()
    for strong in doc.css("strong"):
        t = (strong.text() or "").strip().rstrip(":").lower()
        if t == label_lower:
            return strong
    return None


def get_label_parent(strong: Node) -> Node | None:
    """Return the immediate block-level container of a `<strong>` label.

    Usually this is the `<li>` that wraps both the label and its value. Falls
    back to the parent of whatever element wraps the `<strong>`.
    """
    parent = strong.parent
    while parent is not None and parent.tag not in ("li", "div", "section", "p"):
        parent = parent.parent
    return parent


def value_links(parent: Node, *, exclude: tuple[str, ...] = ()) -> list[Node]:
    """Return direct `<a>` children of `parent`. `exclude` filters by link text."""
    out: list[Node] = []
    for a in parent.css("a"):
        t = (a.text() or "").strip()
        if not t:
            continue
        if t in exclude:
            continue
        out.append(a)
    return out


def text_after_strong(strong: Node) -> str:
    """Return all text inside `strong`'s parent, with the `<strong>` element removed.

    Strips the `<strong>Label</strong>` substring from the parent's HTML, then
    strips remaining HTML tags, then collapses whitespace. Robust against
    upstream whitespace variations inside the parent's `<li>`.

    Used for fields whose value is plain text following the label (e.g. `Released`,
    `Description`, `Official Translation`).
    """
    parent = strong.parent
    if parent is None:
        return ""
    parent_html = parent.html or ""
    # Strip the strong element (case-insensitive, multiline).
    cleaned = _STRONG_TAG_RE.sub("", parent_html, count=1)
    # Strip all remaining HTML tags.
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    # Collapse whitespace.
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    # Strip leading colons left over from "Label:".
    return cleaned.lstrip(":").strip()


def list_items(parent: Node) -> list[Node]:
    """Return all `<li>` elements that are direct children of a `<ul>`/`<ol>`
    inside `parent`.

    Uses `ul > li` / `ol > li` to exclude `parent` itself when `parent` is an
    `<li>` (selectolax's `css()` includes self when it matches the selector).
    """
    items = list(parent.css("ul > li"))
    items.extend(parent.css("ol > li"))
    # De-duplicate while preserving order — a node may match both patterns if
    # the HTML is malformed.
    seen: set[int] = set()
    out: list[Node] = []
    for li in items:
        # selectolax Node doesn't expose a stable hash, so use id() as a
        # best-effort de-dup key. (Same Python object → same id.)
        if id(li) in seen:
            continue
        seen.add(id(li))
        out.append(li)
    return out


def direct_text(node: Node) -> str:
    """Return the text of `node` excluding text from child elements.

    Used when a `<span>` contains both a value and trailing labels — e.g.
    the chapter title `<span>` whose `<span>` siblings carry "Last Read".
    """
    # selectolax's Node.text() supports `deep=False` to skip nested element text.
    try:
        return node.text(deep=False) or ""
    except TypeError:
        # Older selectolax fallback: regex strip all child element tags' text.
        html_str = node.html or ""
        # Remove all child element tags and their text content.
        # Approach: parse children, take only top-level text nodes.
        # selectolax doesn't expose text node iteration directly, so use a regex
        # that strips the opening tags of children + their inner text.
        # Simpler: take everything before the first child element's tag.
        # But that loses content interleaved with comments. For our use case
        # (chapter title spans are simple), this regex is sufficient.
        first_child_match = re.search(r"<\w", html_str)
        if first_child_match:
            return html_str[: first_child_match.start()].strip()
        return html_str.strip()


def yes_no_to_bool(s: str | None) -> bool | None:
    """Convert Yes/No/Oui/Non to bool. Returns `None` if not a known yes/no string."""
    if s is None:
        return None
    s = s.strip().lower()
    if s in {"yes", "true", "1", "y", "oui"}:
        return True
    if s in {"no", "false", "0", "n", "non"}:
        return False
    return None


def extract_year(s: str | None) -> int | None:
    """Find the first plausible 4-digit year (1900-2099) in `s`."""
    if not s:
        return None
    m = _YEAR_RE.search(s)
    if not m:
        return None
    return int(m.group(0))


def parse_chapter_number(title: str | None) -> float | None:
    """Best-effort extraction of a numeric chapter index from a title string.

    Examples:
        "Chapter 200"        → 200.0
        "Chapter 12.5"        → 12.5
        "Episode 7: Recap"    → 7.0
        "Special"             → None
        "Chapter 200: End"   → 200.0
    """
    if not title:
        return None
    m = _CHAPTER_NUM_RE.search(title)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def split_associated_names(text: str | None) -> list[str]:
    """Split WeebCentral's free-text 'Associated Name(s)' value into a list.

    Upstream uses newline, comma, or semicolon separators inconsistently.
    """
    if not text:
        return []
    parts = re.split(r"[\n,;]+", text)
    return [p.strip() for p in parts if p.strip()]


def parse_relation_from_text(text: str | None) -> str | None:
    """Extract a relation keyword from a `(Relation)` string.

    Accepts the raw `<span>` text "(Alternate Story)" or just "Alternate Story".
    Returns the bare keyword (e.g. "Alternate Story") or `None` if it isn't a
    known relation.
    """
    if not text:
        return None
    text = text.strip().strip("()").strip()
    known_relations = {
        "Sequel", "Prequel", "Side Story", "Alternate Story",
        "Alternate Version", "Spin-Off", "Adaptation", "Parent Story",
        "Summary", "Other", "Main Story", "Recommendation",
    }
    return text if text in known_relations else None


def parse_relation_from_title(title: str) -> tuple[str, str | None]:
    """Strip a trailing `(Relation)` from a related-series link title.

    Returns `(clean_title, relation_or_none)`.

    Examples:
        "Solo Leveling (Volume) (Alternate Story)" → ("Solo Leveling (Volume)", "Alternate Story")
        "Solo Leveling: Ragnarok"                   → ("Solo Leveling: Ragnarok", None)
    """
    relation: str | None = None
    cleaned = title
    known_relations = {
        "Sequel", "Prequel", "Side Story", "Alternate Story",
        "Alternate Version", "Spin-Off", "Adaptation", "Parent Story",
        "Summary", "Other", "Main Story",
    }
    m = _TRAILING_RELATION_RE.search(cleaned)
    if m and m.group(1) in known_relations:
        relation = m.group(1)
        cleaned = _TRAILING_RELATION_RE.sub("", cleaned).strip()
    return cleaned, relation


def extract_series_id_from_url(url: str) -> str | None:
    """Pull the series ID (segment 3) out of a `/series/{id}[/slug]` URL."""
    if not url:
        return None
    m = re.search(r"/series/([^/?#]+)", url)
    return m.group(1) if m else None


def extract_slug_from_url(url: str) -> str | None:
    """Pull the slug (segment 4, optional) out of a `/series/{id}/{slug}` URL."""
    if not url:
        return None
    m = re.search(r"/series/[^/?#]+/([^/?#]+)", url)
    return m.group(1) if m else None


def normalize_type(s: str | None) -> str:
    """Normalize a WeebCentral Type string to one of our enum values."""
    if not s:
        return "unknown"
    s = s.strip().lower()
    mapping = {
        "manga": "manga",
        "manhwa": "manhwa",
        "manhua": "manhua",
        "oel": "oel",
        "oel manga": "oel",
        "western": "oel",
    }
    return mapping.get(s, "unknown")


def normalize_status(s: str | None) -> str:
    """Normalize a WeebCentral Status string to one of our enum values."""
    if not s:
        return "unknown"
    s = s.strip().lower()
    mapping = {
        "ongoing": "ongoing",
        "complete": "complete",
        "completed": "complete",
        "hiatus": "hiatus",
        "canceled": "canceled",
        "cancelled": "canceled",
        "on hiatus": "hiatus",
    }
    return mapping.get(s, "unknown")
