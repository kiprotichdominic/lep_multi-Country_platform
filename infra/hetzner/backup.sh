#!/usr/bin/env bash
# Run ON the server from cron: dumps the database and keeps the last 7 days.
# Backups live outside the deploy folder, because each deploy rsyncs with --delete.
#   crontab -e  →  30 2 * * * /home/apps/lep/infra/hetzner/backup.sh >> /home/apps/lep-backups/backup.log 2>&1
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/home/apps/lep-backups}"
KEEP_DAYS="${KEEP_DAYS:-7}"

mkdir -p "$BACKUP_DIR"
file="$BACKUP_DIR/lep-$(date -u +%Y%m%dT%H%M%SZ).dump"

# Custom format: compressed, and restorable table by table with pg_restore.
docker exec lep-db pg_dump -U lep -d lep --format=custom > "$file.tmp"
mv "$file.tmp" "$file"
find "$BACKUP_DIR" -name 'lep-*.dump' -mtime +"$KEEP_DAYS" -delete

echo "$(date -u +%FT%TZ) wrote $file ($(du -h "$file" | cut -f1))"
