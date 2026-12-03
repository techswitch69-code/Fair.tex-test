#!/usr/bin/env bash
# All-in-one start: migrate + (optionally) seed, run FastAPI on loopback :8000,
# then run Spring Boot on the public $PORT. Used by Dockerfile.render.
set -euo pipefail

BACKEND_PORT=8000
PUBLIC_PORT="${PORT:-3000}"

echo "[start] applying database migrations ..."
( cd /app/backend && alembic upgrade head )

if [ "${SEED_ON_START:-false}" = "true" ]; then
  echo "[start] seeding ..."
  ( cd /app/backend && python3 scripts/seed.py ) || echo "[start] seed skipped/failed (non-fatal)"
fi

echo "[start] launching FastAPI backend on 127.0.0.1:${BACKEND_PORT} ..."
# Loopback only — the backend is never exposed publicly; the frontend proxies it.
( cd /app/backend && PORT="${BACKEND_PORT}" UVICORN_HOST=127.0.0.1 \
    python3 -m uvicorn app.main:app --host 127.0.0.1 --port "${BACKEND_PORT}" ) &
BACKEND_PID=$!

# If the backend dies, take the whole container down so the platform restarts it.
trap 'kill -TERM "${BACKEND_PID}" 2>/dev/null || true' EXIT TERM INT

echo "[start] waiting for backend health ..."
for i in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:${BACKEND_PORT}/api/health" >/dev/null 2>&1; then
    echo "[start] backend is up."; break
  fi
  if ! kill -0 "${BACKEND_PID}" 2>/dev/null; then
    echo "[start] backend exited during startup" >&2; exit 1
  fi
  sleep 1
done

echo "[start] launching Spring Boot frontend on 0.0.0.0:${PUBLIC_PORT} ..."
# Conservative heap: a 512 MB free instance must also fit Python + uvicorn.
exec java -Xmx256m -XX:MaxRAMPercentage=55.0 \
  -Dserver.port="${PUBLIC_PORT}" \
  -Dfairtax.api.base-url="http://127.0.0.1:${BACKEND_PORT}" \
  -jar /app/app.jar
