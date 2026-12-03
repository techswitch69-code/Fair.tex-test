#!/usr/bin/env bash
# Backend container entrypoint: wait for DB, migrate, optionally seed, then run.
set -euo pipefail

DB_HOST="${DB_HOST:-db}"
DB_PORT="${DB_PORT:-5432}"

echo "[entrypoint] waiting for database at ${DB_HOST}:${DB_PORT} ..."
for i in $(seq 1 60); do
  if python -c "import socket; socket.create_connection(('${DB_HOST}', ${DB_PORT}), timeout=2).close()" 2>/dev/null; then
    echo "[entrypoint] database is reachable."
    break
  fi
  [ "$i" -eq 60 ] && echo "[entrypoint] database not reachable after 60s; continuing anyway." >&2
  sleep 1
done

echo "[entrypoint] applying database migrations ..."
alembic upgrade head

if [ "${SEED_ON_START:-false}" = "true" ]; then
  echo "[entrypoint] seeding baseline data ..."
  python scripts/seed.py || echo "[entrypoint] seed skipped/failed (non-fatal)."
fi

echo "[entrypoint] starting: $*"
exec "$@"
