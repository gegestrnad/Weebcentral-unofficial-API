"""Internal normalized domain models.

These describe the *parsed* shape of WeebCentral data before it is serialized
into the API response schema (see `schemas.py`). They are intentionally strict
so parser regressions surface during validation rather than leaking broken
data to API consumers.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class SeriesType(str, Enum):
    """Normalized values for the WeebCentral 'Type' field."""

    manga = "manga"
    manhwa = "manhwa"
    manhua = "manhua"
    oel = "oel"
    unknown = "unknown"


class SeriesStatus(str, Enum):
    """Normalized values for the WeebCentral 'Status' field."""

    ongoing = "ongoing"
    complete = "complete"
    hiatus = "hiatus"
    canceled = "canceled"
    unknown = "unknown"


class RelatedRelation(str, Enum):
    """Relation type for entries under 'Related Series(s)'."""

    sequel = "Sequel"
    prequel = "Prequel"
    side_story = "Side Story"
    alternate_story = "Alternate Story"
    alternate_version = "Alternate Version"
    spin_off = "Spin-Off"
    adaptation = "Adaptation"
    parent_story = "Parent Story"
    summary = "Summary"
    other = "Other"


class RelatedSeries(BaseModel):
    """A single entry under 'Related Series(s)'."""

    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    slug: str | None = None
    url: str
    relation: str | None = None


class SearchResult(BaseModel):
    """One entry returned by `/search/data`."""

    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    slug: str | None = None
    url: str
    cover_url: str | None = None
    type: str | None = None
    official_translation: bool = False
    anime_adaptation: bool = False


class Chapter(BaseModel):
    """A single chapter entry from `full-chapter-list`."""

    model_config = ConfigDict(extra="ignore")

    id: str
    number: float | None = None
    title: str | None = None
    url: str
    published_at: str | None = None  # preserve upstream ISO-8601 string verbatim
    official: bool = False


class SeriesMetadata(BaseModel):
    """Full normalized series record."""

    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    url: str
    slug: str | None = None

    authors: list[str] = Field(default_factory=list)
    alternative_titles: list[str] = Field(default_factory=list)
    genres: list[str] = Field(default_factory=list)

    type: SeriesType = SeriesType.unknown
    status: SeriesStatus = SeriesStatus.unknown
    release_year: int | None = None

    official_translation: bool = False
    anime_adaptation: bool = False
    adult_content: bool = False

    description: str | None = None

    related_series: list[RelatedSeries] = Field(default_factory=list)
    recommendations: list[RelatedSeries] = Field(default_factory=list)

    cover: dict[str, str] | None = None

    # Original wording for fields where normalization loses information.
    source_status: str | None = None
    source_type: str | None = None

    fetched_at: datetime
    parser_version: str

    def api_url(self, base: str) -> str:
        """Canonical WeebCentral URL — uses slug if available, else just the id."""
        if self.slug:
            return f"{base.rstrip('/')}/series/{self.id}/{self.slug}"
        return f"{base.rstrip('/')}/series/{self.id}"
