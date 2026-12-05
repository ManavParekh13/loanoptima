#!/bin/sh
set -e
# Apply migrations before serving (idempotent).
if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  python -m alembic upgrade head
fi
exec "$@"
