#!/usr/bin/env bash
# Create (or update the password of) a database and its owner role for one application in
# the shared Postgres, with the extensions JobRadar-style apps need (pgvector, unaccent).
# The superuser creates the extensions, so the app role needs no extra rights. Other roles
# cannot connect to the database. The password is read from stdin (never on a command line).
# Usage (on the server): printf '%s' "$PASSWORD" | sudo create-app-db <name>
set -euo pipefail

NAME="${1:?usage: create-app-db <name>   (password on stdin)}"
[[ "$NAME" =~ ^[a-z][a-z0-9_]{1,30}$ ]] || { echo "invalid name: $NAME" >&2; exit 1; }
PASSWORD=$(cat)
[[ "$PASSWORD" =~ ^[A-Za-z0-9]{16,}$ ]] || { echo "password: 16+ letters/digits" >&2; exit 1; }

PSQL=(/usr/local/bin/k3s kubectl -n infra exec -i postgres-0 -- psql -U postgres -v ON_ERROR_STOP=1 -qX)

{ printf '\\set name %s\n\\set pw %s\n' "$NAME" "$PASSWORD"; cat <<'SQL'
SELECT format('CREATE ROLE %I LOGIN', :'name')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'name') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L', :'name', :'pw') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'name', :'name')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'name') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'name') \gexec
SQL
} | "${PSQL[@]}"

"${PSQL[@]}" -d "$NAME" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS unaccent;
SQL
echo "database $NAME ready"
