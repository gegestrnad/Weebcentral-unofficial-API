"""Shared test fixtures."""
from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _read(rel: str) -> str:
    return (FIXTURES_DIR / rel).read_text(encoding="utf-8")


@pytest.fixture
def search_html() -> str:
    return _read("search/solo_leveling.html")


@pytest.fixture
def series_html() -> str:
    return _read("series/solo_leveling.html")


@pytest.fixture
def chapters_html() -> str:
    return _read("chapters/solo_leveling.html")
