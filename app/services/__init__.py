"""Service layer package.

Each service is responsible for one domain area:
- `SearchService` — `/search/data` fetching and parsing.
- `SeriesService` — series metadata page fetching and parsing.
- `ChapterService` — `full-chapter-list` fetching and parsing.

All three follow the same pattern:
1. Build a cache key.
2. Try the cache; if fresh, return.
3. Coalesce concurrent identical requests.
4. Fetch upstream with retry.
5. Parse + validate.
6. Store in cache.
7. Return normalized model + provenance metadata.
"""
