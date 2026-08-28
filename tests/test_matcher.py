"""Tests for the title matcher (resolve endpoint scoring)."""
from __future__ import annotations

from app.services.matcher import normalize_title, score_candidate


def test_normalize_basic():
    assert normalize_title("Solo Leveling") == "solo leveling"
    assert normalize_title("  Solo  Leveling  ") == "solo leveling"
    assert normalize_title("Solo-Leveling") == "solo leveling"
    assert normalize_title("Solo_Leveling") == "solo leveling"


def test_normalize_apostrophes():
    assert normalize_title("Berserk's") == "berserk s"
    assert normalize_title("Berserk\u2019s") == "berserk s"


def test_normalize_diacritics():
    assert normalize_title("Café") == "cafe"
    assert normalize_title("naïve") == "naive"


def test_score_exact_raw_match():
    m = score_candidate("Solo Leveling", title="Solo Leveling")
    assert m.score == 100


def test_score_normalized_exact_match():
    """Case/whitespace differences fall to normalized-exact (+90)."""
    m = score_candidate("solo leveling", title="Solo   Leveling")
    assert m.score == 90


def test_score_alternative_title():
    """A match in alternative_titles is worth +75."""
    m = score_candidate(
        "Only I level up",
        title="Solo Leveling",
        alternative_titles=["Only I level up"],
    )
    assert m.score == 75
    assert m.matched_field == "alternative_titles"


def test_score_starts_with():
    """A prefix match is worth +60."""
    m = score_candidate("Solo", title="Solo Leveling")
    assert m.score == 60


def test_score_contains():
    """A substring match is worth +40."""
    m = score_candidate("Leveling", title="Solo Leveling")
    assert m.score == 40


def test_score_no_match():
    """Completely unrelated strings should score 0 (or low fuzzy)."""
    m = score_candidate("Berserk", title="Solo Leveling")
    assert m.score <= 30


def test_score_picks_best_across_alternatives():
    """The matcher should pick the best score across title + alts."""
    m = score_candidate(
        "Solo Leveling",
        title="SL: Ragnarok",  # weak match
        alternative_titles=["Solo Leveling"],  # exact alt match
    )
    # Exact alt match (75) beats any partial title match.
    assert m.score == 75
    assert m.matched_field == "alternative_titles"
