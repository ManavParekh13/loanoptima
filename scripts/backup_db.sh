#!/bin/sh
# Logical backup of the LoanOptima database from the running compose stack.
set -eu
mkdir -p backups
stamp=$(date -u +%Y%m%dT%H%M%SZ)
out="backups/loanoptima-$stamp.sql.gz"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --clean --if-exists' | gzip > "$out"
echo "backup written: $out"
