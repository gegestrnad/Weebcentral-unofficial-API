"""SQLite-backed TTL cache + request coalescing.

Two layers:
- `Cache` — durable on-disk SQLite store keyed by `(kind, key)`.
- `RequestCoalescer` — in-process async lock keyed by `(kind, key)` that
  collapses N concurrent requests into one upstream fetch.

Both layers live in this module so the service layer can request
"fetch-or-cache" semantics with one call.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings

log = logging.getLogger(__name__)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utcnow_ts() -> float:
    return time.time()


class Cache:
    """SQLite TTL cache.

    Each entry stores: `kind`, `key`, `data_json`, `etag`, `last_modified`,
    `fetched_at` (ISO), `expires_at` (epoch seconds), `parser_version`.

    `kind` ∈ {"search", "series", "chapters"}.
    """

    DDL = """
    CREATE TABLE IF NOT EXISTS cache_entries (
        kind           TEXT NOT NULL,
        key            TEXT NOT NULL,
        data_json      TEXT NOT NULL,
        etag           TEXT,
        last_modified  TEXT,
        fetched_at     TEXT NOT NULL,
        expires_at     REAL NOT NULL,
        parser_version TEXT,
        PRIMARY KEY (kind, key)
    );

    CREATE INDEX IF NOT EXISTS idx_cache_expires_at
        ON cache_entries(expires_at);
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._db_path: Path | None = None
        self._lock = asyncio.Lock() if False else None  # not used; per-key locks live in coalescer
        self._initialized = False

    def init(self) -> None:
        """Open the SQLite database and create the schema if needed."""
        if self._initialized:
            return
        if not self.settings.cache_enabled:
            log.info("cache: disabled via CACHE_ENABLED=false")
            self._initialized = True
            return
        path = self.settings.cache_db_resolved
        self._db_path = path
        with self._connect() as conn:
            conn.executescript(self.DDL)
            conn.commit()
        log.info("cache: opened SQLite database at %s", path)
        self._initialized = True

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        assert self._db_path is not None, "cache.init() must be called first"
        conn = sqlite3.connect(self._db_path, isolation_level=None, timeout=15.0)
        # WAL gives us concurrent readers + one writer without locking the DB.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            yield conn
        finally:
            conn.close()

    # ── Get / put ────────────────────────────────────────────────

    def get(self, kind: str, key: str) -> dict[str, Any] | None:
        """Return cached payload if not expired, else None."""
        if not self.settings.cache_enabled:
            return None
        if not self._initialized:
            self.init()
        assert self._db_path is not None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT data_json, etag, last_modified, fetched_at, expires_at, parser_version
                  FROM cache_entries
                 WHERE kind = ? AND key = ?
                """,
                (kind, key),
            ).fetchone()
        if row is None:
            return None
        data_json, etag, last_modified, fetched_at, expires_at, parser_version = row
        if expires_at <= _utcnow_ts():
            return None  # stale
        try:
            data = json.loads(data_json)
        except json.JSONDecodeError:
            log.warning("cache: corrupt JSON for kind=%s key=%s — dropping", kind, key)
            self.delete(kind, key)
            return None
        return {
            "data": data,
            "etag": etag,
            "last_modified": last_modified,
            "fetched_at": fetched_at,
            "expires_at": expires_at,
            "parser_version": parser_version,
        }

    def put(
        self,
        kind: str,
        key: str,
        data: Any,
        *,
        ttl: int,
        etag: str | None = None,
        last_modified: str | None = None,
        parser_version: str | None = None,
    ) -> None:
        """Insert/replace a cache entry. Silently no-op when caching is disabled."""
        if not self.settings.cache_enabled:
            return
        if not self._initialized:
            self.init()
        assert self._db_path is not None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cache_entries
                    (kind, key, data_json, etag, last_modified, fetched_at, expires_at, parser_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(kind, key) DO UPDATE SET
                    data_json      = excluded.data_json,
                    etag           = excluded.etag,
                    last_modified  = excluded.last_modified,
                    fetched_at     = excluded.fetched_at,
                    expires_at     = excluded.expires_at,
                    parser_version = excluded.parser_version
                """,
                (
                    kind,
                    key,
                    json.dumps(data, ensure_ascii=False, default=str),
                    etag,
                    last_modified,
                    _utcnow_iso(),
                    _utcnow_ts() + max(1, int(ttl)),
                    parser_version,
                ),
            )

    def delete(self, kind: str, key: str) -> None:
        if not self.settings.cache_enabled or not self._initialized:
            return
        assert self._db_path is not None
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM cache_entries WHERE kind = ? AND key = ?",
                (kind, key),
            )

    def purge_expired(self) -> int:
        """Delete all expired entries. Returns the number of rows deleted."""
        if not self.settings.cache_enabled or not self._initialized:
            return 0
        assert self._db_path is not None
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM cache_entries WHERE expires_at <= ?",
                (_utcnow_ts(),),
            )
            return cur.rowcount or 0


class RequestCoalescer:
    """Per-key async lock that collapses concurrent identical fetches.

    When 5 clients ask for the same series at once, only one upstream fetch
    fires; the other 4 await the same Future and receive the same result.
    """

    def __init__(self) -> None:
        self._inflight: dict[str, asyncio.Future[Any]] = {}

    @contextmanager
    def _slot(self, key: str) -> Iterator[asyncio.Future[Any] | None]:
        """Reserve a slot for `key`. Yields an existing Future if another
        caller is already fetching, or a fresh Future if we're the leader.
        Yields `None` if we are a follower (just await the existing Future).
        """
        if key in self._inflight:
            yield None  # we are a follower
            return
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._inflight[key] = fut
        try:
            yield fut
        finally:
            # Only the leader should pop the slot.
            if self._inflight.get(key) is fut:
                self._inflight.pop(key, None)

    async def run(self, key: str, coro_factory: Callable[[], Awaitable[Any]]) -> Any:
        """Run `coro_factory()` exactly once for `key`, sharing the result.

        `coro_factory` is a zero-arg callable that returns a coroutine — we
        call it lazily only on the leader path so followers don't pay the
        cost of constructing a coroutine they'll never await.
        """
        with self._slot(key) as fut:
            if fut is None:
                # Follower path — wait for the leader.
                return await self._inflight[key]
            # Leader path — actually run the fetch.
            try:
                result = await coro_factory()
            except BaseException as exc:
                # Propagate the error to all waiters, then re-raise.
                fut.set_exception(exc)
                raise
            else:
                fut.set_result(result)
                return result


# ─── Module-level singleton accessor ─────────────────────────────────

_cache_instance: Cache | None = None
_coalescer_instance: RequestCoalescer | None = None


def get_cache(settings: Settings) -> Cache:
    global _cache_instance
    if _cache_instance is None:
        _cache_instance = Cache(settings)
        _cache_instance.init()
    return _cache_instance


def get_coalescer() -> RequestCoalescer:
    global _coalescer_instance
    if _coalescer_instance is None:
        _coalescer_instance = RequestCoalescer()
    return _coalescer_instance


def reset_singletons() -> None:
    """Reset module-level singletons. Test-only."""
    global _cache_instance, _coalescer_instance
    _cache_instance = None
    _coalescer_instance = None
