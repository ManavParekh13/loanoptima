#!/bin/sh
# Restore a backup produced by backup_db.sh into the running compose stack.
set -eu
file="${1:?usage: restore_db.sh backups/loanoptima-<stamp>.sql.gz}"
gunzip -c "$file" | docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
echo "restored from $file"
