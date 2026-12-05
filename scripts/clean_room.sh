#!/bin/sh
# Sprint 14 clean-room verification: start from nothing, prove the stack builds and works.
set -eu
cd "$(dirname "$0")/.."
# Pick a working Python (on Windows "python3" may be a Store stub).
if python3 -c "" >/dev/null 2>&1; then PY=python3; else PY=python; fi
echo "==> removing local environments and containers"
docker compose down -v --remove-orphans --rmi local || true
rm -rf backend/.venv frontend/node_modules frontend/dist
test -f .env || $PY scripts/make_env.py
echo "==> building and starting from scratch"
docker compose build --no-cache
docker compose up -d
echo "==> waiting for the API"
for i in $(seq 1 60); do
  if curl -fsS http://localhost:${BACKEND_PORT:-8000}/api/v1/ready >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS http://localhost:${BACKEND_PORT:-8000}/api/v1/health
curl -fsS http://localhost:${BACKEND_PORT:-8000}/api/v1/ready
curl -fsS http://localhost:${FRONTEND_PORT:-8080}/healthz
echo "==> end-to-end smoke test through the web proxy"
$PY scripts/smoke_test.py --base-url http://localhost:${FRONTEND_PORT:-8080}
echo "==> clean-room verification passed"
