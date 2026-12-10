#!/usr/bin/env bash
# Daily backup of the shared Postgres (k3s namespace "infra"): one pg_dump -Fc per database
# plus roles (globals), kept for 7 days in /var/backups/postgres. Files belong to
# root:admin (0640), so the admin user can download them with scp.
# Installed as /usr/local/bin/pg-backup and run from /etc/cron.d/pg-backup.
set -euo pipefail

DIR=/var/backups/postgres
KEEP_DAYS=7
KUBECTL="/usr/local/bin/k3s kubectl -n infra"
POD=postgres-0
STAMP=$(date +%F)
GROUP=${BACKUP_GROUP:-admin}  # the SSH user that downloads the backups

install -d -m 750 -o root -g "$GROUP" "$DIR"
umask 027

dbs=$($KUBECTL exec "$POD" -- psql -U postgres -AtXc \
  "select datname from pg_database where not datistemplate and datname <> 'postgres' order by 1")

for db in $dbs; do
  out="$DIR/$db-$STAMP.dump"
  $KUBECTL exec "$POD" -- pg_dump -U postgres -Fc "$db" > "$out.tmp"
  mv "$out.tmp" "$out"
done
$KUBECTL exec "$POD" -- pg_dumpall -U postgres --globals-only > "$DIR/globals-$STAMP.sql.tmp"
mv "$DIR/globals-$STAMP.sql.tmp" "$DIR/globals-$STAMP.sql"

chgrp "$GROUP" "$DIR"/*
find "$DIR" -type f -mtime +$((KEEP_DAYS - 1)) -delete
echo "$(date -Is) backup ok: $dbs"
