#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# ORBIT end-to-end stack: migrate the database, start API + worker + web app,
# wait until everything is ready, and (optionally) run the Playwright suite.
# Used locally and in CI (.github/workflows/ci.yml, job `e2e`).
#
# The stack is fully deterministic and needs no API keys: dev identity
# (APP_ENV=development, DEV_AUTH_ENABLED=true, VITE_AUTH_MODE=dev),
# LLM_PROVIDER=deterministic, EMBEDDING_PROVIDER=deterministic, lexical reranker.
#
# Usage:
#   scripts/e2e-stack.sh start           migrate, start everything, wait for readiness
#   scripts/e2e-stack.sh stop            stop every process this script started
#   scripts/e2e-stack.sh status          show what is running
#   scripts/e2e-stack.sh run [args...]   start, run `playwright test [args...]`, stop
#   scripts/e2e-stack.sh env             print the variables the Playwright specs read
#
# Database: POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_HOST, POSTGRES_PORT from the
# environment; the database is E2E_POSTGRES_DB (default orbit_e2e) and must
# already exist with pgvector available. DATABASE_URL is ignored on purpose so
# the suite can never run against a development database by accident.
#   eval "$(scripts/dev-postgres.sh env)"    # local, without Docker
#
# Other settings (defaults in brackets):
#   E2E_HOST [127.0.0.1]  E2E_API_PORT [8100]  E2E_WEB_PORT [5180]
#   E2E_STATE_DIR [<repo>/var/e2e]   pid files, logs, uploaded files
#   E2E_WEB_MODE [preview]  preview = production build served by `vite preview`
#                           (CSP enforced); dev = Vite dev server
#   E2E_SKIP_INSTALL [0]    1 = do not run `uv sync` / `pnpm install`
#   E2E_DEV_USERS [dev-alice,dev-bob,dev-carol,dev-demo]   identities offered by the app
#                          (dev-demo is used only by the screenshot script)
#   UV [uv]  PNPM [pnpm]
#
# Secrets are never printed: logs go to files under E2E_STATE_DIR and the
# summary shows only hosts, ports and the database name.
# Compatible with macOS bash 3.2 and GNU/Linux.
# -----------------------------------------------------------------------------
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"

HOST="${E2E_HOST:-127.0.0.1}"
API_PORT="${E2E_API_PORT:-8100}"
WEB_PORT="${E2E_WEB_PORT:-5180}"
STATE="${E2E_STATE_DIR:-$ROOT/var/e2e}"
WEB_MODE="${E2E_WEB_MODE:-preview}"
DB_NAME="${E2E_POSTGRES_DB:-orbit_e2e}"
DEV_USERS="${E2E_DEV_USERS:-dev-alice,dev-bob,dev-carol,dev-demo}"
UV="${UV:-uv}"
PNPM="${PNPM:-pnpm}"

API_URL="http://$HOST:$API_PORT"
WEB_URL="http://$HOST:$WEB_PORT"
SERVICES="api worker web"

log() { printf '[e2e-stack] %s\n' "$*"; }
die() { printf '[e2e-stack] error: %s\n' "$*" >&2; exit 1; }

pid_file() { printf '%s/%s.pid' "$STATE" "$1"; }
log_file() { printf '%s/logs/%s.log' "$STATE" "$1"; }

alive() { # service -> 0 when its recorded pid is running
  local file pid
  file="$(pid_file "$1")"
  [[ -f "$file" ]] || return 1
  pid="$(cat "$file")"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

port_in_use() { # port
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
  else
    (exec 3<>"/dev/tcp/$HOST/$1") 2>/dev/null
  fi
}

http_ok() { # url -> 0 on HTTP 200
  [[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$1" || true)" == "200" ]]
}

# Backend environment for the API, the worker and the migration. Exported in a
# subshell only, so the caller's shell is never modified.
backend_env() {
  [[ -n "${POSTGRES_PASSWORD:-}" ]] || die "POSTGRES_PASSWORD is not set (eval \"\$(scripts/dev-postgres.sh env)\" locally)"
  unset DATABASE_URL
  export POSTGRES_DB="$DB_NAME"
  export POSTGRES_USER="${POSTGRES_USER:-orbit}"
  export POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
  export POSTGRES_PORT="${POSTGRES_PORT:-5432}"
  export APP_ENV=development DEV_AUTH_ENABLED=true LOG_LEVEL=INFO
  export CORS_ALLOWED_ORIGINS="http://$HOST:$WEB_PORT,http://localhost:$WEB_PORT,http://127.0.0.1:$WEB_PORT"
  export LLM_PROVIDER=deterministic LLM_MODEL="" LLM_API_KEY="" LLM_BASE_URL=""
  export EMBEDDING_PROVIDER=deterministic EMBEDDING_MODEL="" EMBEDDING_API_KEY="" EMBEDDING_BASE_URL=""
  export RERANKER_ENABLED=true RERANKER_PROVIDER=lexical RERANKER_MODEL=""
  export ACADEMIC_SEARCH_ENABLED=true WEB_SEARCH_PROVIDER="" WEB_SEARCH_API_KEY="" SEMANTIC_SCHOLAR_API_KEY=""
  export CLERK_SECRET_KEY="" CLERK_ISSUER="" CLERK_JWKS_URL=""
  export STORAGE_DIR="$STATE/storage"
  export PYTHONUNBUFFERED=1
}

spawn() { # service workdir command... (stdout/stderr -> log file, pid -> pid file)
  local name="$1" dir="$2"
  shift 2
  (
    cd "$dir"
    nohup "$@" >"$(log_file "$name")" 2>&1 </dev/null &
    echo $! >"$(pid_file "$name")"
  )
  log "started $name (pid $(cat "$(pid_file "$name")"), log $(log_file "$name"))"
}

wait_for() { # service description check-command...
  local name="$1" what="$2" deadline
  shift 2
  deadline=$((SECONDS + ${E2E_READY_TIMEOUT:-120}))
  until "$@"; do
    if ! alive "$name"; then
      log "$name exited before it became ready; last log lines:"
      tail -n 40 "$(log_file "$name")" >&2 || true
      return 1
    fi
    if ((SECONDS >= deadline)); then
      log "timed out waiting for $what; last log lines:"
      tail -n 40 "$(log_file "$name")" >&2 || true
      return 1
    fi
    sleep 1
  done
  log "$what is ready"
}

worker_started() { grep -q '"worker started"' "$(log_file worker)" 2>/dev/null; }

start() {
  command -v curl >/dev/null 2>&1 || die "curl is required"
  mkdir -p "$STATE/logs" "$STATE/storage"
  for service in $SERVICES; do
    alive "$service" && die "$service is already running (pid $(cat "$(pid_file "$service")")); run '$0 stop' first"
  done
  for port in "$API_PORT" "$WEB_PORT"; do
    port_in_use "$port" && die "port $port is already in use; set E2E_API_PORT / E2E_WEB_PORT"
  done

  (
    backend_env
    cd "$BACKEND"
    if [[ "${E2E_SKIP_INSTALL:-0}" != "1" ]]; then
      log "installing locked backend dependencies"
      "$UV" sync --frozen >/dev/null
    fi
    log "migrating database '$DB_NAME'"
    "$UV" run --frozen --no-sync alembic upgrade head >"$(log_file migrate)" 2>&1 \
      || { tail -n 40 "$(log_file migrate)" >&2; die "migration failed"; }
    # Run the interpreter directly (not through `uv run`) so the recorded pid
    # is the server process itself and `stop` can signal it.
    python="$("$UV" run --frozen --no-sync python -c 'import sys; print(sys.executable)')"
    spawn api "$BACKEND" "$python" -m uvicorn --factory app.main:create_app \
      --host "$HOST" --port "$API_PORT" --no-access-log
    spawn worker "$BACKEND" "$python" -m app.workers
  )

  (
    cd "$FRONTEND"
    if [[ "${E2E_SKIP_INSTALL:-0}" != "1" ]]; then
      log "installing locked frontend dependencies"
      "$PNPM" install --frozen-lockfile >/dev/null
    fi
    export VITE_AUTH_MODE=dev VITE_API_BASE_URL="$API_URL" VITE_DEV_USERS="$DEV_USERS" VITE_CLERK_PUBLISHABLE_KEY=""
    vite="$FRONTEND/node_modules/.bin/vite"
    case "$WEB_MODE" in
      preview)
        log "building the web app (production build, dev auth mode)"
        "$PNPM" build >"$(log_file build)" 2>&1 || { tail -n 40 "$(log_file build)" >&2; die "frontend build failed"; }
        spawn web "$FRONTEND" "$vite" preview --host "$HOST" --port "$WEB_PORT" --strictPort
        ;;
      dev)
        spawn web "$FRONTEND" "$vite" --host "$HOST" --port "$WEB_PORT" --strictPort
        ;;
      *) die "E2E_WEB_MODE must be preview or dev" ;;
    esac
  )

  wait_for api "API readiness ($API_URL/api/ready)" http_ok "$API_URL/api/ready" || { stop; exit 1; }
  wait_for worker "worker" worker_started || { stop; exit 1; }
  wait_for web "web app ($WEB_URL)" http_ok "$WEB_URL/" || { stop; exit 1; }
  # An SPA deep link must serve the app shell too.
  http_ok "$WEB_URL/research/00000000-0000-4000-8000-000000000000" || { log "SPA fallback failed"; stop; exit 1; }
  log "stack ready: web $WEB_URL · api $API_URL · database $DB_NAME"
  print_env
}

stop_service() { # service
  local file pid i
  file="$(pid_file "$1")"
  [[ -f "$file" ]] || return 0
  pid="$(cat "$file")"
  if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
    kill -CONT "$pid" 2>/dev/null || true # in case a spec paused it
    kill -TERM "$pid" 2>/dev/null || true
    for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 1
    done
    if kill -0 "$pid" 2>/dev/null; then
      log "$1 did not stop after 15 s; sending SIGKILL"
      kill -KILL "$pid" 2>/dev/null || true
    fi
    log "stopped $1 (pid $pid)"
  fi
  rm -f "$file"
}

stop() {
  local service
  for service in web worker api; do
    stop_service "$service"
  done
}

status() {
  local service
  for service in $SERVICES; do
    if alive "$service"; then
      log "$service running (pid $(cat "$(pid_file "$service")"))"
    else
      log "$service not running"
    fi
  done
}

print_env() {
  echo "export E2E_BASE_URL=$WEB_URL"
  echo "export E2E_API_URL=$API_URL"
  echo "export E2E_WORKER_PID_FILE=$(pid_file worker)"
}

run() {
  start
  trap stop EXIT
  local code=0
  (
    cd "$FRONTEND"
    export E2E_BASE_URL="$WEB_URL" E2E_API_URL="$API_URL" E2E_WORKER_PID_FILE="$(pid_file worker)"
    "$PNPM" exec playwright test "$@"
  ) || code=$?
  return "$code"
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  env) print_env ;;
  run) shift; run "$@" ;;
  *) echo "usage: $0 start|stop|status|run [playwright args...]|env" >&2; exit 2 ;;
esac
