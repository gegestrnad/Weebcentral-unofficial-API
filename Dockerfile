# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_HOME=/app

# Create a non-root user for runtime.
RUN groupadd --gid 1000 app && \
    useradd  --uid 1000 --gid app --home-dir /app --shell /usr/sbin/nologin app && \
    mkdir -p /app/data && chown -R app:app /app

WORKDIR /app

# Install dependencies first to leverage layer caching.
COPY pyproject.toml README.md ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip && \
    pip install \
      "fastapi>=0.110" \
      "uvicorn[standard]>=0.27" \
      "httpx>=0.27" \
      "selectolax>=0.3.21" \
      "pydantic>=2.6" \
      "pydantic-settings>=2.2" \
      "python-multipart>=0.0.9" \
      "rapidfuzz>=3.6"

# Copy source.
COPY app/ ./app/

USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0) if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health').status==200 else 1"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
