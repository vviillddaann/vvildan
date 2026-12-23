#!/bin/sh
# Dumps the database once per UTC day and keeps the 5 newest copies.
# Runs as the `backup` service in compose.yaml; the connection comes from PG* variables.

set -u

BACKUP_DIR=${BACKUP_DIR:-/backups/daily}
KEEP=5
umask 077

backup() {
    file="$BACKUP_DIR/$(date -u +%Y-%m-%d).dump"
    # One copy per day, so restarts and deploys don't push older days out.
    [ -f "$file" ] && return 0

    mkdir -p "$BACKUP_DIR" || return 1
    if ! pg_dump --format=custom --file="$file.tmp"; then
        rm -f "$file.tmp"
        echo "Backup failed, retrying later" >&2
        return 1
    fi
    # Hand the copy to the owner of the mounted folder, so the host user can restore it.
    chown "$(stat -c %u:%g "$BACKUP_DIR/..")" "$BACKUP_DIR" "$file.tmp" || return 1
    mv "$file.tmp" "$file" || return 1
    echo "Backup saved: $file"

    ls -1 "$BACKUP_DIR"/????-??-??.dump | sort -r | tail -n +$((KEEP + 1)) |
        while read -r old; do
            rm -f "$old"
        done
}

while true; do
    backup
    sleep 3600
done
