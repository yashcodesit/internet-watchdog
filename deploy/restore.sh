#!/bin/sh
set -eu
cd /backups
file=${1:?Supply an archive filename}
target=${2:?Supply a new restore database name}
case "$file" in *[!a-zA-Z0-9._-]*) exit 2;; esac
case "$target" in *[!a-z0-9_]*) exit 2;; esac
case "$target" in restore_?*) ;; *) echo 'Use restore_ followed by a unique name' >&2; exit 2;; esac
[ "${#target}" -le 63 ]
test -f "$file"
test -f "$file.sha256"
test "$(sha256sum "$file")" = "$(cat "$file.sha256")"
pg_restore --list "$file" >/dev/null
createdb -U postgres --owner=watchdog --template=template0 "$target"
pg_restore -U postgres --role=watchdog --single-transaction --exit-on-error \
    --no-owner --no-privileges --dbname="$target" "$file"
psql -U postgres -d "$target" -v ON_ERROR_STOP=1 -c 'SELECT version_num FROM alembic_version; SELECT count(*) AS watches FROM watches;'
