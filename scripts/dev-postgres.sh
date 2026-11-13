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

# A valid, fixed locale: on macOS an invalid LC_* makes the postmaster abort
# with "postmaster became multithreaded during startup".
pg() { LC_ALL=C LANG=C "$PG_BIN/$1" "${@:2}"; }

running() { pg pg_ctl -D "$DATA" status >/dev/null 2>&1; }

case "${1:-status}" in
  init)
    mkdir -p "$ROOT/var"
    umask 077
    if [[ ! -f "$DATA/PG_VERSION" ]]; then
      python3 -c 'import secrets; print(secrets.token_urlsafe(24))' > "$PASSFILE"
      pg initdb -D "$DATA" -U orbit --auth=scram-sha-256 --pwfile="$PASSFILE" \
        --encoding=UTF8 --no-locale >/dev/null
      printf "listen_addresses = 'localhost'\nport = %s\n" "$PORT" >> "$DATA/postgresql.conf"
    fi
    running || pg pg_ctl -D "$DATA" -l "$LOG" -w start >/dev/null
    export PGPASSWORD; PGPASSWORD="$(cat "$PASSFILE")"
    for db in orbit orbit_test; do
      exists="$(pg psql -h localhost -p "$PORT" -U orbit -d postgres -tAc \
        "SELECT 1 FROM pg_database WHERE datname = '$db'")"
      [[ "$exists" == "1" ]] || pg createdb -h localhost -p "$PORT" -U orbit "$db"
    done
    echo "ready on localhost:$PORT (databases: orbit, orbit_test)"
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
