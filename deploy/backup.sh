#!/bin/sh
set -eu
umask 077
trap 'exit 0' TERM INT
cd /backups
while :; do
    file="watchdog-$(date -u +%Y%m%dT%H%M%SZ)-$(hostname).dump"
    test ! -e "$file"
    pg_dump --format=custom --no-owner --no-privileges --file="$file.partial"
    pg_restore --list "$file.partial" >/dev/null
    mv "$file.partial" "$file"
    sha256sum "$file" > "$file.sha256"
    echo "Backup complete: $file"
    [ "${1:-once}" = daily ] || exit 0
    sleep 86400 &
    wait "$!"
done
