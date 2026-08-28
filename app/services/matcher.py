"""Title-matching utility for `/api/v1/series/resolve`.

Implements the scoring rubric from plan §10:

    Exact title match       +100
    Normalized exact        +90
    Alternative title       +75
    Starts with             +60
    Contains                +40
    Fuzzy similarity        +0..40

Normalization is intentionally forgiving — case, whitespace, hyphens,
apostrophes, and common punctuation are all flattened before comparison.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

try:
    from rapidfuzz import fuzz
except ImportError:  # pragma: no cover — runtime fallback only
    fuzz = None  # type: ignore[assignment]

# ─── Normalization ──────────────────────────────────────────────────

_APOSTROPHES = set("\u2019\u2018\u02bc\u0060\u00b4")
_PUNCT_RE = re.compile(r"[^\w\s]")
_WS_RE = re.compile(r"\s+")


def normalize_title(s: str) -> str:
    """Lowercase, strip diacritics, replace punctuation, collapse whitespace."""
    if not s:
        return ""
    # NFKD normalize to split diacritics from base chars, then drop combining marks.
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    # Normalize apostrophes to plain '
    s = "".join("'" if ch in _APOSTROPHES else ch for ch in s)
    # Strip punctuation except apostrophes (which we keep for titles like "Berserk's").
    s = s.replace("'", " ").replace("-", " ").replace("_", " ")
    s = _PUNCT_RE.sub(" ", s)
    s = _WS_RE.sub(" ", s).strip().lower()
    return s


# ─── Scoring ────────────────────────────────────────────────────────


@dataclass
class MatchScore:
    """Score breakdown for a single candidate title."""

    score: int
    matched_field: str  # "title" | "alternative_titles"
    matched_value: str


def score_candidate(
    query: str,
    *,
    title: str,
    alternative_titles: list[str] | None = None,
) -> MatchScore:
    """Score one search candidate against the query.

    Returns the highest non-zero score across title + alternative titles.
    Per plan §10, alternative-title matches cap at +75 (less than a canonical
    title match) — so an exact match on the canonical title beats an exact
    match on an alternative title.
    A score of 0 means no meaningful match.
    """
    q = normalize_title(query)
    if not q:
        return MatchScore(0, "title", title)

    # Try the canonical title first (no cap).
    best = _score_one(q, title or "", cap=None)
    best_field = "title"
    best_value = title or ""

    # Then each alternative title — capped at 75 per plan §10.
    for alt in alternative_titles or []:
        s = _score_one(q, alt, cap=75)
        if s.score > best.score:
            best = s
            best_field = "alternative_titles"
            best_value = alt

    return MatchScore(best.score, best_field, best_value)


def _score_one(q: str, candidate: str, *, cap: int | None = None) -> MatchScore:
    """Score one (query, candidate) pair using the plan §10 rubric.

    `cap` limits the returned score — used to suppress alt-title matches below
    canonical-title matches.
    """
    if not candidate:
        return MatchScore(0, "title", candidate)
    raw = candidate
    norm = normalize_title(candidate)
    if not norm:
        return MatchScore(0, "title", raw)

    # Exact raw match (case-insensitive).
    if raw.strip().lower() == q:
        score = 100
    elif norm == q:
        # Normalized exact match.
        score = 90
    elif norm.startswith(q) or q.startswith(norm):
        # Starts with.
        score = 60
    elif q in norm or norm in q:
        # Contains.
        score = 40
    elif fuzz is not None:
        # Fuzzy similarity (only if rapidfuzz is available).
        ratio = fuzz.ratio(q, norm) / 100.0  # 0.0 - 1.0
        score = int(ratio * 40) if ratio >= 0.6 else 0
    else:
        score = 0

    if cap is not None:
        score = min(score, cap)

    return MatchScore(score, "title", raw)
