#!/bin/sh
set -eu

if [ -z "${ANALYST_DB_PASSWORD:-}" ]; then
  echo "ANALYST_DB_PASSWORD must be set before the read-only role is created." >&2
  exit 1
fi
if [ -z "${ANALYST_HISTORY_PASSWORD:-}" ]; then
  echo "ANALYST_HISTORY_PASSWORD must be set before the history role is created." >&2
  exit 1
fi

psql \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set=reader_password="$ANALYST_DB_PASSWORD" \
  --set=history_password="$ANALYST_HISTORY_PASSWORD" \
  --file=/tmp/create_reader.sql
