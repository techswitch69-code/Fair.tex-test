# FairTax backend — FastAPI + PostgreSQL (production image)
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Non-root runtime user; owns the local storage dir used when no S3 bucket is set.
RUN chmod +x docker-entrypoint.sh \
    && useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/.storage \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Bind :: (dual-stack) so the backend is reachable over Railway's private network
# (IPv6) AND via IPv4 locally. PORT follows the platform convention (Railway sets
# it; set it to 8000 on Railway for a deterministic internal address), else 8000.
ENV UVICORN_HOST=::

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=5 \
    CMD curl -fsS "http://127.0.0.1:${PORT:-8000}/api/health" || curl -fsS "http://[::1]:${PORT:-8000}/api/health" || exit 1

ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["sh", "-c", "uvicorn app.main:app --host ${UVICORN_HOST:-::} --port ${PORT:-8000}"]
