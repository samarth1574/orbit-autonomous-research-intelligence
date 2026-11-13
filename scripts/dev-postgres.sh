#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Local PostgreSQL + pgvector for development and DB tests WITHOUT Docker.
#
# Uses Homebrew's postgresql@17 and pgvector. Data lives in var/pgdata
# (git-ignored). The server listens on localhost only, port ORBIT_PG_PORT
# (default 54329), with password authentication. The password is generated
# on `init` and stored in var/pgdata.password (mode 600) — never committed.
#
# With Docker available, `docker compose up db` is the equivalent.
#
# Usage:
#   scripts/dev-postgres.sh init     # create cluster + databases orbit, orbit_test
#   scripts/dev-postgres.sh start|stop|status
#   eval "$(scripts/dev-postgres.sh env)"   # export DATABASE_URL + ORBIT_TEST_DATABASE_URL
# -----------------------------------------------------------------------------
set -euo pipefail

PG_BIN="${PG_BIN:-/opt/homebrew/opt/postgresql@17/bin}"
ROOT="$(git rev-parse --show-toplevel)"
DATA="${ORBIT_PG_DATA:-$ROOT/var/pgdata}"
PASSFILE="${DATA}.password"
PORT="${ORBIT_PG_PORT:-54329}"
LOG="$ROOT/var/postgres.log"

pg() { "$PG_BIN/$1" "${@:2}"; }

case "${1:-status}" in
  init)
    if [[ -d "$DATA" ]]; then echo "already initialised: $DATA"; exit 0; fi
    mkdir -p "$ROOT/var"
    umask 077
    python3 -c 'import secrets; print(secrets.token_urlsafe(24))' > "$PASSFILE"
    pg initdb -D "$DATA" -U orbit --auth=scram-sha-256 --pwfile="$PASSFILE" --encoding=UTF8 >/dev/null
    printf "listen_addresses = 'localhost'\nport = %s\n" "$PORT" >> "$DATA/postgresql.conf"
    pg pg_ctl -D "$DATA" -l "$LOG" -w start >/dev/null
    export PGPASSWORD; PGPASSWORD="$(cat "$PASSFILE")"
    pg createdb -h localhost -p "$PORT" -U orbit orbit
    pg createdb -h localhost -p "$PORT" -U orbit orbit_test
    echo "initialised and started on localhost:$PORT (databases: orbit, orbit_test)"
    ;;
  start)  pg pg_ctl -D "$DATA" -l "$LOG" -w start ;;
  stop)   pg pg_ctl -D "$DATA" -w stop ;;
  status) pg pg_ctl -D "$DATA" status ;;
  env)
    password="$(cat "$PASSFILE")"
    echo "export POSTGRES_USER=orbit POSTGRES_HOST=localhost POSTGRES_PORT=$PORT POSTGRES_DB=orbit"
    echo "export POSTGRES_PASSWORD='$password'"
    echo "export ORBIT_TEST_DATABASE_URL='postgresql+psycopg://orbit:${password}@localhost:${PORT}/orbit_test'"
    ;;
  *) echo "usage: $0 init|start|stop|status|env" >&2; exit 2 ;;
esac
