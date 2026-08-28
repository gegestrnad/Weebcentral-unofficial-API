"""FastAPI application factory and ASGI entry point.

Run locally with:

    uvicorn app.main:app --reload --port 8000

Or via the included `Dockerfile` / `compose.yaml`.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app import __version__
from app.config import Settings, get_settings
from app.routes import health as health_routes
from app.routes import search as search_routes
from app.routes import series as series_routes

log = logging.getLogger(__name__)


# ─── Lifespan: init cache + close fetchers on shutdown ──────────────


def _make_lifespan(
    settings: Settings,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """Build a lifespan handler that closes over `settings`.

    We capture settings explicitly rather than calling `get_settings()` here
    so tests can pass in a non-default Settings instance.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Init the SQLite cache on startup.
        from app.cache import get_cache
        get_cache(settings)
        log.info(
            "weebcentral-api %s starting up | upstream=%s | cache=%s | parser=%s",
            __version__,
            settings.weebcentral_base_url,
            "on" if settings.cache_enabled else "off",
            settings.parser_version,
        )
        try:
            yield
        finally:
            # Close any fetchers that the services created and stashed on app.state.
            for attr in ("search_service", "series_service", "chapter_service"):
                svc = getattr(app.state, attr, None)
                if svc is None:
                    continue
                close = getattr(svc, "close", None)
                if close is None:
                    continue
                try:
                    await close()
                except Exception:
                    log.exception("error closing %s", attr)

    return lifespan


# ─── Rate-limit middleware ──────────────────────────────────────────


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP sliding-window rate limiter.

    Uses a simple in-memory deque of timestamps per IP. Suitable for a single
    process; for multi-worker deployments, swap this out for a Redis-backed
    implementation.
    """

    def __init__(self, app: Any, max_requests_per_minute: int) -> None:
        super().__init__(app)
        self.max = max_requests_per_minute
        self.window = 60.0  # seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Don't rate-limit health checks or docs.
        path = request.url.path
        if path.endswith("/health") or path.startswith("/docs") or path.startswith("/openapi"):
            return await call_next(request)

        client = request.client.host if request.client else "unknown"
        now = time.time()
        async with self._lock:
            bucket = self._hits[client]
            # Drop entries older than the window.
            cutoff = now - self.window
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max:
                retry_after = int(self.window - (now - bucket[0])) or 1
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={
                        "error": {
                            "code": "RATE_LIMITED",
                            "message": "Too many requests. Please slow down.",
                        }
                    },
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)
        return await call_next(request)


# ─── Factory ────────────────────────────────────────────────────────


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    app = FastAPI(
        title="WeebCentral Unofficial Metadata API",
        description=(
            "Unofficial REST API that parses and normalizes publicly visible "
            "manga/manhwa/manhua series metadata from weebcentral.com.\n\n"
            "**This project is not affiliated with WeebCentral.** "
            "Use responsibly and respect the upstream service's terms."
        ),
        version=__version__,
        docs_url="/docs" if settings.debug else None,
        redoc_url="/redoc" if settings.debug else None,
        openapi_url="/openapi.json" if settings.debug else None,
        lifespan=_make_lifespan(settings),
    )

    # Override the get_settings dependency so route handlers receive the same
    # Settings instance that create_app was called with (important for tests).
    from app.config import get_settings as _get_settings

    def _override_get_settings() -> Settings:
        return settings

    app.dependency_overrides[_get_settings] = _override_get_settings

    # Middleware (order: outermost first).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    app.add_middleware(RateLimitMiddleware, max_requests_per_minute=settings.rate_limit_per_minute)

    # Routers — all under /api/v1.
    # We use `prefix=` on include_router (rather than mounting a sub-app) so
    # that `app.dependency_overrides` applies to every route — mounted
    # sub-apps don't inherit dependency_overrides from their parent.
    app.include_router(health_routes.router, prefix="/api/v1", tags=["meta"])
    app.include_router(search_routes.router, prefix="/api/v1", tags=["search"])
    app.include_router(series_routes.router, prefix="/api/v1", tags=["series"])

    # Root redirect → /docs (when debug) or a tiny landing page.
    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "name": "WeebCentral Unofficial Metadata API",
            "version": __version__,
            "docs": "/docs" if settings.debug else "(docs disabled)",
            "health": "/api/v1/health",
        }

    return app


# ASGI entry point — `uvicorn app.main:app`
app = create_app()


# ─── Logging config ────────────────────────────────────────────────


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-5s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )


_configure_logging()
