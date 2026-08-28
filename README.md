# WeebCentral Unofficial Metadata API

> **Unofficial.** This project is not affiliated with, endorsed by, or
> connected to WeebCentral. It parses publicly visible HTML for personal
> use. Use responsibly — respect the upstream service's terms, rate
> limits, and robots directives.

A small, self-hosted REST API that fetches and normalizes publicly visible
manga / manhwa / manhua series metadata from [weebcentral.com](https://weebcentral.com/).

The boundary is deliberately narrow:

```
Client → /api/v1/* → Service layer → Cache → WeebCentral fetcher → Parser → Normalized model
```

WeebCentral's HTML is treated as an *implementation detail*. Clients of this
API depend only on the normalized JSON schema, not on the upstream DOM.

---

## Scope (v1)

- ✅ Search `/api/v1/search`
- ✅ Series metadata `/api/v1/series/{id}`
- ✅ Chapter list `/api/v1/series/{id}/chapters`
- ✅ Title resolution `/api/v1/series/resolve?q=...`
- ✅ SQLite TTL cache + request deduplication
- ✅ Per-IP rate limiting
- ✅ Parser regression tests (frozen HTML fixtures)

Explicitly out of scope:

- ❌ Downloading chapter images
- ❌ Account automation / login
- ❌ Bypassing access controls
- ❌ Browser automation as a hard dependency
- ❌ Redis, task queues, background crawlers

---

## Quick start

### Local (no Docker)

```bash
# 1. Create a venv and install deps
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 2. Configure
cp .env.example .env
# Edit .env if needed (defaults work fine for local dev)

# 3. Run the test suite
pytest -v

# 4. Start the server
uvicorn app.main:app --reload --port 8000
```

Open <http://localhost:8000/docs> (when `DEBUG=true`) or hit the endpoints directly:

```bash
curl http://localhost:8000/api/v1/health
curl 'http://localhost:8000/api/v1/search?q=solo+leveling'
curl http://localhost:8000/api/v1/series/01J76XYCPSY3C4BNPBRY8JMCBE
curl http://localhost:8000/api/v1/series/01J76XYCPSY3C4BNPBRY8JMCBE/chapters
curl 'http://localhost:8000/api/v1/series/resolve?q=solo+leveling'
```

### Docker

```bash
cp .env.example .env
docker compose up --build -d
docker compose logs -f
```

The SQLite cache persists to `./data/cache.db` (a Docker volume).

---

## API reference

All endpoints live under `/api/v1/`. The full OpenAPI spec is served at
`/openapi.json` and rendered at `/docs` and `/redoc` when `DEBUG=true`.

### `GET /api/v1/health`

```json
{
  "status": "ok",
  "version": "0.1.0",
  "upstream": "https://weebcentral.com",
  "cache": "enabled",
  "parser_version": "1.0.0"
}
```

### `GET /api/v1/search`

| Param      | Type   | Default       | Allowed |
|------------|--------|---------------|---------|
| `q`        | string | — (required)  | free text |
| `page`     | int    | 1             | ≥ 1 |
| `limit`    | int    | (no limit)    | 1–50 |
| `sort`     | string | `Best Match`  | `Best Match` \| `Last Updated` \| `Newest` \| `Top Rated` \| `Name` \| `Release Year` |
| `order`    | string | `Descending`  | `Ascending` \| `Descending` |
| `official` | string | `Any`         | `Any` \| `True` \| `False` |
| `anime`    | string | `Any`         | `Any` \| `True` \| `False` |
| `adult`    | string | `Any`         | `Any` \| `True` \| `False` |
| `type`     | string | —             | forwarded upstream (e.g. `Manga`, `Manhwa`) |
| `tags`     | string[] | —           | repeated `&tags=Action&tags=Adventure` |

```json
{
  "query": "solo leveling",
  "page": 1,
  "sort": "Best Match",
  "order": "Descending",
  "results": [
    {
      "id": "01J76XYCPSY3C4BNPBRY8JMCBE",
      "title": "Solo Leveling",
      "url": "https://weebcentral.com/series/01J76XYCPSY3C4BNPBRY8JMCBE/Solo-Leveling",
      "slug": "Solo-Leveling",
      "cover_url": "https://temp.compsci88.com/cover/fallback/01J76XYCPSY3C4BNPBRY8JMCBE.jpg",
      "type": "Manhwa",
      "official_translation": true,
      "anime_adaptation": true
    }
  ],
  "source": {
    "site": "weebcentral",
    "last_fetched": "2026-08-27T12:00:00Z",
    "parser_version": "1.0.0",
    "cache": "miss"
  }
}
```

### `GET /api/v1/series/{id}`

Returns the full normalized metadata record. The `id` is WeebCentral's ULID.

```json
{
  "id": "01J76XYCPSY3C4BNPBRY8JMCBE",
  "title": "Solo Leveling",
  "url": "https://weebcentral.com/series/01J76XYCPSY3C4BNPBRY8JMCBE",
  "authors": ["GEE So-Lyung", "JANG Sung-Lak", "Redice Studio"],
  "alternative_titles": ["Only I level up"],
  "genres": ["Action", "Adventure", "Fantasy", "Shounen"],
  "type": "manhwa",
  "status": "complete",
  "release_year": 2018,
  "official_translation": true,
  "anime_adaptation": true,
  "adult_content": false,
  "description": "E-class hunter Jinwoo Sung is the weakest of them all...",
  "related_series": [
    {"id": "01J76XYEJVJ5H6AXPYWS4G0CFV", "title": "Solo Leveling (Volume)", "url": "...", "relation": "Alternate Story"}
  ],
  "recommendations": [ /* 6+ related series */ ],
  "cover": {"url": "https://temp.compsci88.com/cover/fallback/01J76XYCPSY3C4BNPBRY8JMCBE.jpg"},
  "source": {"site": "weebcentral", "last_fetched": "...", "parser_version": "1.0.0", "cache": "miss"}
}
```

### `GET /api/v1/series/{id}/chapters`

| Param    | Type | Default | Notes |
|----------|------|---------|-------|
| `limit`  | int  | —       | 1–5000 |
| `offset` | int  | 0       | ≥ 0 |

```json
{
  "series_id": "01J76XYCPSY3C4BNPBRY8JMCBE",
  "chapters": [
    {
      "id": "01J76XZ666GREP4DQDKEP1YDZG",
      "number": 200.0,
      "title": "Chapter 200",
      "url": "https://weebcentral.com/chapters/01J76XZ666GREP4DQDKEP1YDZG",
      "published_at": "2024-09-07T17:04:15.717Z",
      "official": true
    }
  ],
  "source": {"site": "weebcentral", "...": "..."}
}
```

Chapters are returned in upstream order (typically newest-first).

### `GET /api/v1/series/resolve?q={title}`

Best-effort title → series resolution. Scores candidates using the rubric
below and returns the best match plus low-confidence alternatives.

| Param       | Type | Default | Notes |
|-------------|------|---------|-------|
| `q`         | str  | —       | required |
| `threshold` | int  | 60      | 0–100; minimum score for a confident match |

Scoring:

```
Exact title match       +100
Normalized exact        +90
Alternative title       +75
Starts with             +60
Contains                +40
Fuzzy similarity        +0..40
```

```json
{
  "query": "solo leveling",
  "match": {"id": "01J76XYCPSY3C4BNPBRY8JMCBE", "title": "Solo Leveling", "url": "...", "score": 100},
  "alternatives": []
}
```

When no candidate clears `threshold`, `match` is `null` and the top 5
candidates are returned in `alternatives`.

---

## Error model

All errors use a consistent shape:

```json
{
  "error": {
    "code": "UPSTREAM_BLOCKED",
    "message": "WeebCentral temporarily rejected the request.",
    "upstream_status": 403
  }
}
```

| HTTP | `code`                  | When |
|------|-------------------------|------|
| 400  | `BAD_REQUEST`           | Invalid query or series id format |
| 404  | `UPSTREAM_NOT_FOUND` / `SERIES_NOT_FOUND` | Upstream returned 404 |
| 429  | `UPSTREAM_RATE_LIMITED` | Upstream returned 429 (or our rate limit hit you) |
| 502  | `UPSTREAM_NETWORK_ERROR`| DNS / connection / TLS failure |
| 503  | `UPSTREAM_BLOCKED` / `UPSTREAM_UNAVAILABLE` | Upstream 403 or 5xx |
| 504  | `UPSTREAM_TIMEOUT`      | Upstream did not respond in time |

Internal stack traces are never exposed to clients.

---

## Configuration

All settings are environment variables (see `.env.example`):

| Variable                  | Default                  | Notes |
|---------------------------|--------------------------|-------|
| `APP_HOST` / `APP_PORT`   | `0.0.0.0` / `8000`       | listen |
| `DEBUG`                   | `false`                  | enables `/docs` and `/redoc` |
| `WEEBCENTRAL_BASE_URL`    | `https://weebcentral.com`| upstream root |
| `UPSTREAM_TIMEOUT`        | `20`                     | seconds |
| `UPSTREAM_MAX_CONCURRENCY`| `4`                      | max concurrent upstream requests |
| `UPSTREAM_MAX_RETRIES`    | `2`                      | retry attempts on retryable errors |
| `CACHE_DB_PATH`           | `./data/cache.db`        | SQLite file |
| `CACHE_ENABLED`           | `true`                   | set to `false` to bypass cache |
| `CACHE_SEARCH_TTL`        | `600`                    | seconds |
| `CACHE_SERIES_TTL`        | `86400`                  | seconds (24h) |
| `CACHE_CHAPTER_TTL`       | `1800`                   | seconds (30m) |
| `RATE_LIMIT_PER_MINUTE`   | `60`                     | per-IP requests per minute |
| `PARSER_VERSION`          | `1.0.0`                  | bump when parser logic changes |

---

## Architecture

```
┌────────────┐
│   Client    │
└──────┬──────┘
       ▼
┌─────────────────────┐
│  FastAPI /api/v1/*   │  ← rate limit, CORS, error envelope
└──────┬──────────────┘
       ▼
┌─────────────────────┐
│   Service layer     │  ← cache lookup + request coalescing
└──────┬──────────────┘
       ▼
┌─────────────────────┐   ┌──────────────────────┐
│   Fetcher (httpx)   │ ← │   SQLite cache       │
└──────┬──────────────┘   └──────────────────────┘
       ▼
┌─────────────────────┐
│  Parser (selectolax)│  ← label-based, not positional
└──────┬──────────────┘
       ▼
┌─────────────────────┐
│ Normalized pydantic  │  ← strict schema, validated
└─────────────────────┘
```

Key design rules:

- **Scrape layer is independent of the API layer.** The `app/scraper/`
  package has no FastAPI dependency and can be unit-tested in isolation.
- **Parsers are label-based.** Every metadata field lives in a
  `<li><strong>Label</strong> value</li>` row on WeebCentral; we look up
  by label text, not by `:nth-child()` selectors. (See `recon-notes.md`.)
- **No client-supplied URLs.** Series IDs are validated and used to
  construct upstream URLs locally. The API never fetches an arbitrary URL
  the caller asks for.
- **Cache + dedup.** SQLite stores normalized JSON with TTL; an in-process
  async lock collapses N concurrent identical requests into one upstream
  fetch.

---

## Parser versioning

The parser version (`PARSER_VERSION`) is stored with every cached record.
When upstream HTML changes and you update a parser:

1. Bump `PARSER_VERSION` (e.g. `1.0.0` → `1.1.0`).
2. Run `pytest` against the frozen fixtures in `tests/fixtures/`.
3. (Optional) invalidate stale cache entries with the older version.

---

## Tests

```bash
pytest -v
```

The parser regression tests use HTML snapshots saved under
`tests/fixtures/{search,series,chapters}/`. New fixtures should be added
when WeebCentral changes its HTML — the tests will fail loudly so you
know to investigate.

---

## Roadmap (post-v1)

- Optional Playwright-based `BrowserFetcher` for anti-bot fallback.
- Redis cache backend for multi-worker deployments.
- `/api/v1/debug/series/{id}` development-only debug endpoint.
- Prometheus metrics for `cache_hit_rate`, `upstream_*_rate`, etc.
- Cover-image proxy endpoint.

---

## License

MIT. See `pyproject.toml`.
