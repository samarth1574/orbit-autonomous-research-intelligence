# ORBIT — Deployment guide

_Phase 12 · 2026-11-13._ How to run ORBIT locally, configure every setting,
operate PostgreSQL + pgvector (including backup and restore), and deploy the
production topology.

> **Status.** Real deployment is **BLOCKED**: there are no hosting-platform,
> managed-database or Clerk production credentials, so nothing has been deployed
> and this guide names no live URL. The container images and the full Compose
> stack are built and smoke-tested **in CI only** (Docker is not installed on
> the development machine); until that CI job has run they are unverified. What
> *was* run locally is marked as such below (E2E stack, migrations from an empty
> database, backup and restore).

Contents: [1 Local environment](#1-local-environment) ·
[2 Environment variables](#2-environment-variables) ·
[3 PostgreSQL + pgvector](#3-postgresql--pgvector) ·
[4 Migrations](#4-migrations) ·
[5 Backup and restore](#5-backup-and-restore) ·
[6 Clerk](#6-clerk-authentication) ·
[7 Model, embedding and search providers](#7-model-embedding-and-search-providers) ·
[8 Worker](#8-worker) ·
[9 Production topology](#9-production-topology) ·
[10 SSE through a reverse proxy](#10-sse-through-a-reverse-proxy) ·
[11 Recovery semantics](#11-recovery-semantics) ·
[12 Production checklist](#12-production-checklist)

## 1. Local environment

Three ways to run the stack, all from the repository root. Copy the example
configuration first and never commit the result:

```bash
cp .env.example .env    # git-ignored; set POSTGRES_PASSWORD and any keys you have
```

| Mode | Use it for | Command |
|---|---|---|
| Host processes | Day-to-day development (hot reload) | see [README › Run it locally](../README.md#run-it-locally) |
| Docker Compose | The production topology on one machine | `docker compose up -d --build` |
| E2E stack | Playwright, screenshots, CI | `scripts/e2e-stack.sh start` |

**Docker Compose** (`docker-compose.yml`) starts `db` (pgvector/pgvector:pg17,
persistent volume `pgdata`) → `migrate` (one-off `alembic upgrade head`) →
`api` and `worker` (one image, `backend/Dockerfile`, sharing the `storage`
volume for uploads and model weights) → `web` (`frontend/Dockerfile`, static
build on an unprivileged nginx with SPA fallback). Ports bind to `127.0.0.1`
only: web `http://localhost:8080`, API `http://localhost:8000`. Without Clerk
keys set `DEV_AUTH_ENABLED=true` and `VITE_AUTH_MODE=dev` in `.env` (the
development identity; refused when `APP_ENV=production`). `docker compose up -d db`
still starts only the database, as before.

**E2E stack** (`scripts/e2e-stack.sh`) needs a PostgreSQL with pgvector and an
existing database `orbit_e2e` (override with `E2E_POSTGRES_DB`; `DATABASE_URL`
is ignored so the suite never touches a development database). It migrates,
starts the API (`:8100`), worker and a production build of the web app served
by `vite preview` (`:5180`, CSP enforced) in deterministic mode with the dev
identity, waits for `/api/ready`, the worker and an SPA deep link, and prints
the variables the specs read:

```bash
eval "$(scripts/dev-postgres.sh env)"   # local PostgreSQL without Docker
scripts/e2e-stack.sh start              # or: scripts/e2e-stack.sh run [playwright args]
eval "$(scripts/e2e-stack.sh env)" && (cd frontend && pnpm e2e)
(cd frontend && pnpm screenshots)       # regenerates docs/screenshots/*.png
scripts/e2e-stack.sh stop
```

Logs, pid files and uploaded files go to `var/e2e/` (git-ignored).

## 2. Environment variables

Every backend variable is validated at start-up by `backend/app/core/config.py`
(the API **and** the worker refuse unsafe production configuration; messages
name settings, never values). Empty values mean "unset". Placeholders below are
safe examples — `CHANGE_ME` must be replaced, `…` stands for a value you obtain
from the provider. **Never put a secret in a `VITE_*` variable**: those are
compiled into public JavaScript.

### APPLICATION

| Variable | Default | Production | Notes |
|---|---|---|---|
| `APP_ENV` | `development` | `production` | `development` \| `test` \| `production`. Production enables the refusals in §12 and disables `/api/docs`. |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173` | required | Comma-separated exact web origins, e.g. `https://orbit.example.com`. `*` is refused in production. |
| `STORAGE_DIR` | `<repo>/var` (image: `/data`) | shared volume | Uploads (`uploads/{workspace}/{document}`) and the local model cache (`models/`). The API writes uploads, the worker reads them: both must mount the same storage. |
| `MAX_UPLOAD_MB` | `25` | | Enforced while streaming (413). Keep `VITE_MAX_UPLOAD_MB` equal. |
| `CHUNK_SIZE_WORDS` / `CHUNK_OVERLAP_WORDS` | `220` / `40` | | Overlap must be smaller than the size. |
| `PORT` | `8000` | | Container only: the API listen port. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | proxy address | Read by uvicorn: which proxies may set `X-Forwarded-*`. Set it to your load balancer's address range, not `*`. |

### DATABASE

| Variable | Default | Production | Notes |
|---|---|---|---|
| `DATABASE_URL` | unset | either this… | `postgresql+psycopg://orbit:CHANGE_ME@db.example.internal:5432/orbit` (`postgresql://` is normalised). Takes precedence over the parts below. Add `?sslmode=require` for managed databases. |
| `POSTGRES_HOST` / `POSTGRES_PORT` | `localhost` / `5432` | …or these | |
| `POSTGRES_USER` / `POSTGRES_DB` | `orbit` / `orbit` | | |
| `POSTGRES_PASSWORD` | `CHANGE_ME` | required | The built-in placeholder is refused in production (tested). |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `5` | size per process | Per API/worker process; keep the total under the server's connection limit (or use a pooler, see §9). |
| `DB_CONNECT_TIMEOUT_SECONDS` | `5` | | |

### AUTHENTICATION

| Variable | Default | Production | Notes |
|---|---|---|---|
| `CLERK_ISSUER` | unset | required, `https://` | Your Clerk Frontend API URL, e.g. `https://<instance>.clerk.accounts.dev` (development) or your custom Clerk domain. Checked against the JWT `iss`. |
| `CLERK_JWKS_URL` | unset | required, `https://` | `<CLERK_ISSUER>/.well-known/jwks.json`. |
| `CLERK_AUTHORIZED_PARTIES` | unset | required | Comma-separated web origins allowed as the JWT `azp`, e.g. `https://orbit.example.com`. |
| `CLERK_JWKS_CACHE_SECONDS` | `3600` | | JWKS cache TTL (60–86400); unknown `kid`s trigger a rate-limited refetch. |
| `CLERK_SECRET_KEY` | unset | optional | `sk_…`, backend only. Not needed for JWT verification (JWKS is public); reserved for Clerk Backend API use. |
| `DEV_AUTH_ENABLED` | `false` | must be `false` | Development identity (`X-Dev-User`), honoured only with `APP_ENV=development\|test`; production refuses to start with it enabled (tested for the API and the worker). |

### AI PROVIDERS

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `deterministic` | `anthropic` \| `openai` \| `openai_compatible` \| `deterministic` (offline, always labelled "Deterministic demo — not real research"). |
| `LLM_API_KEY` | unset | Provider key (secret). |
| `LLM_MODEL` | unset | Required for `openai` / `openai_compatible` (or set all three role models). Anthropic has built-in defaults (`backend/app/providers/registry.py`). |
| `LLM_BASE_URL` | unset | Required for `openai_compatible`; only endpoints whose compatibility you have verified. |
| `PLANNER_MODEL` / `SYNTHESIS_MODEL` / `VERIFICATION_MODEL` | unset | Per-role overrides of `LLM_MODEL`. |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | `180` / `3` | Apply to every remote model call, including remote embeddings. |

### EMBEDDINGS

| Variable | Default | Notes |
|---|---|---|
| `EMBEDDING_PROVIDER` | settings `deterministic`; `.env.example` and Compose `local` | `deterministic` (feature hashing; tests/CI) \| `local` (fastembed ONNX, needs the `local-ml` extra — included in the image by default — and downloads ~150 MB into `STORAGE_DIR/models` on first use) \| `openai` \| `openai_compatible`. |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` for `local` | |
| `EMBEDDING_API_KEY` / `EMBEDDING_BASE_URL` | unset | Remote providers; deliberately separate from `LLM_API_KEY`. |
| `EMBEDDING_DIMENSIONS` | `384` | Fixed by the `document_chunks` migration; the API refuses to start on a mismatch. Changing it needs a migration and re-embedding. |

### RERANKER

| Variable | Default | Notes |
|---|---|---|
| `RERANKER_ENABLED` | settings `false`; `.env.example` `true` | |
| `RERANKER_PROVIDER` | `lexical` | `lexical` (deterministic) \| `local` (fastembed cross-encoder, `local-ml` extra). |
| `RERANKER_MODEL` | unset | Model override for `local`. |

### SEARCH

| Variable | Default | Notes |
|---|---|---|
| `ACADEMIC_SEARCH_ENABLED` | `true` | arXiv (no key) and Semantic Scholar. |
| `SEMANTIC_SCHOLAR_API_KEY` | unset | Optional; without it Semantic Scholar rate-limits aggressively. |
| `WEB_SEARCH_PROVIDER` | unset | `brave` enables the Brave Search API adapter. |
| `WEB_SEARCH_API_KEY` | unset | Brave key (secret). Without it the web tool is unavailable in live mode. |

Deterministic mode never calls these services; it uses the synthetic fixture
corpus (`backend/app/tools/fixtures/`).

### WORKER

The worker has no settings of its own: it reads the same variables as the API
(database, providers, search, `STORAGE_DIR`). Fixed behaviour (code constants):
poll every 1 s when idle, job lease 120 s renewed every 40 s, 3 attempts per job
with exponential backoff. Image build argument `EXTRAS` (Compose:
`ORBIT_BACKEND_EXTRAS`, default `local-ml`) chooses optional Python extras.

### FRONTEND

Build-time and **public** (compiled into the bundle; `frontend/README.md`).

| Variable | Default | Notes |
|---|---|---|
| `VITE_AUTH_MODE` | required | `clerk` or `dev`; anything else shows a configuration-error screen (no silent fallback). |
| `VITE_CLERK_PUBLISHABLE_KEY` | unset | `pk_test_…` / `pk_live_…`, required with `clerk`. A secret key (`sk_…`) is rejected at start-up. |
| `VITE_API_BASE_URL` | `http://localhost:8000` | API origin; also written into the CSP `connect-src`, so build one image per API origin. |
| `VITE_DEV_USERS` | `dev-alice,dev-bob` | Dev mode identities. |
| `VITE_MAX_UPLOAD_MB` | `25` | Client-side check; keep equal to `MAX_UPLOAD_MB`. |

### OBSERVABILITY

| Variable | Default | Notes |
|---|---|---|
| `LOG_LEVEL` | `INFO` | JSON log lines on stdout with request IDs and a redaction filter (tokens, keys, `Authorization`, credentials in URLs). |
| `ORBIT_GIT_SHA` | `unknown` | Commit recorded in each report's reproducibility metadata; the image takes it as a build argument. |

Health: `GET /api/health` (liveness, no dependencies) and `GET /api/ready`
(`503` when the database is unreachable; never exposes hostnames or errors).
Every response carries `X-Request-ID`. The image's `HEALTHCHECK` runs
`docker/healthcheck.py` (API: `/api/health`, `--ready` for `/api/ready`;
worker: process liveness).

### Compose and E2E only

`COMPOSE_CORS_ALLOWED_ORIGINS` (default `http://localhost:8080,http://127.0.0.1:8080`),
`COMPOSE_API_ORIGIN` (`http://localhost:8000`, baked into the web build),
`COMPOSE_API_PORT` (`8000`), `COMPOSE_WEB_PORT` (`8080`), `ORBIT_BACKEND_EXTRAS`.
`scripts/e2e-stack.sh`: `E2E_POSTGRES_DB`, `E2E_HOST`, `E2E_API_PORT`,
`E2E_WEB_PORT`, `E2E_STATE_DIR`, `E2E_WEB_MODE`, `E2E_SKIP_INSTALL`,
`E2E_DEV_USERS`; the specs read `E2E_BASE_URL`, `E2E_API_URL`,
`E2E_WORKER_PID_FILE`.

## 3. PostgreSQL + pgvector

- PostgreSQL 16 or newer with **pgvector ≥ 0.5** (HNSW); 0.8+ enables iterative
  index scans for filtered vector search. Verified: PostgreSQL 17.12 + pgvector
  0.8.7 (local) and `pgvector/pgvector:pg17` (CI).
- Migration `0001` runs `CREATE EXTENSION IF NOT EXISTS vector`. On managed
  services where the migration role may not create extensions, enable
  `vector` first (dashboard or an admin `CREATE EXTENSION vector;`).
- Migration `0003` creates the `langgraph` schema for LangGraph checkpoints;
  the role needs `CREATE` on the database.
- One role owns the schema and is used by the API, the worker and migrations.
  Use TLS to managed databases (`sslmode=require` or stricter in `DATABASE_URL`).
- Connections: each API or worker process opens up to
  `DB_POOL_SIZE + DB_MAX_OVERFLOW` (10 by default); the worker also keeps a
  checkpoint pool (≤ 4 connections) and each open SSE stream holds one
  dedicated `LISTEN research_events` connection. `LISTEN/NOTIFY` is unreliable
  through a transaction-mode pooler (e.g. PgBouncer in transaction mode): give
  the API a direct or session-mode connection. If `LISTEN` cannot be set up the
  stream falls back to polling persisted events every 2 s.

Without Docker, `scripts/dev-postgres.sh init` runs PostgreSQL 17 + pgvector
from Homebrew on `localhost:54329` (password generated into `var/`).

## 4. Migrations

```bash
cd backend && uv run alembic upgrade head          # host
docker compose run --rm migrate                    # Compose (also runs on `up`)
docker run --rm --env-file prod.env orbit-backend alembic upgrade head   # image
uv run alembic upgrade head --sql > upgrade.sql    # offline SQL for review (no credentials needed)
```

Run migrations as a **one-off job before** rolling out a new API/worker
version (Compose: `api` and `worker` wait for `migrate` to complete
successfully). There is no automated check that an older API runs against a
newer schema, so roll out the new image right after migrating. Every revision
has a `downgrade()`, but restoring a backup (§5) is the supported rollback for
data. Verified locally: `alembic upgrade
head` on an empty `orbit_e2e` database (after dropping every schema) re-created
the extension, all tables and the `langgraph` schema.

## 5. Backup and restore

What must be backed up: the **database** (all schemas: `public` and
`langgraph` — checkpoints are what let an in-flight run resume) **and**
`STORAGE_DIR/uploads` (document rows point at those files; chunks and
embeddings are in the database, but re-ingestion and downloads need the
originals). `STORAGE_DIR/models` is a cache and can be re-downloaded.

**Exactly what was run (2026-11-13, PostgreSQL 17.12 client and server,
database `orbit_e2e` after a full E2E run):**

```bash
export PGPASSWORD=…                     # from scripts/dev-postgres.sh env; never on the command line
PG=/opt/homebrew/opt/postgresql@17/bin

# 1. Backup (custom format: compressed, restorable selectively, parallelisable)
$PG/pg_dump -h localhost -p 54329 -U orbit -d orbit_e2e --format=custom --file=orbit_e2e.dump
$PG/pg_restore --list orbit_e2e.dump | grep -c "TABLE DATA"    # → 26

# 2. Restore into a scratch database
$PG/createdb -h localhost -p 54329 -U orbit orbit_restore_check
$PG/pg_restore -h localhost -p 54329 -U orbit --dbname=orbit_restore_check \
  --no-owner --exit-on-error orbit_e2e.dump

# 3. Verify: exact row count of every table in both databases, then diff
Q="select table_schema||'.'||table_name,
          (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I',
                 table_schema, table_name), false, true, '')))[1]::text
   from information_schema.tables
   where table_schema in ('public','langgraph') and table_type='BASE TABLE' order by 1"
$PG/psql -h localhost -p 54329 -U orbit -d orbit_e2e           -tA -F ' ' -c "$Q" > source.txt
$PG/psql -h localhost -p 54329 -U orbit -d orbit_restore_check -tA -F ' ' -c "$Q" > restored.txt
diff source.txt restored.txt && echo "row counts identical"

# 4. Clean up
$PG/dropdb -h localhost -p 54329 -U orbit orbit_restore_check
rm orbit_e2e.dump source.txt restored.txt
```

Result: the dump was 399 KB and took 0.2 s; the restore took 0.2 s; **row
counts were identical for all 26 tables** (for example `research_tasks` 9,
`evidence` 88, `claims` 162, `citations` 88, `provenance_edges` 1,166,
`research_events` 497, `document_chunks` 4, `langgraph.checkpoints` 213,
`langgraph.checkpoint_writes` 471); the restored database had the same 78
indexes (including the HNSW vector index and the two GIN full-text indexes),
pgvector 0.8.7 and Alembic revision `0003_research`. The scratch database was
dropped afterwards.

Operational notes:

- `pg_dump` takes a consistent snapshot while the API and workers run. For a
  restore, stop the workers and the API first, restore into a **new**
  database, run `alembic upgrade head` (no-op when versions match), switch
  `DATABASE_URL`, then start the API and workers.
- `--no-owner` lets a different role own the restored objects; the extension
  must be creatable (or pre-installed) in the target, as in §3.
- Back up uploads with the same timestamp (e.g. a volume snapshot or
  `tar -C "$STORAGE_DIR" -czf uploads.tgz uploads`), and restore them before
  starting the workers.
- Managed providers' point-in-time recovery replaces step 1 but not the
  uploads backup.

## 6. Clerk authentication

Not yet exercised with a real Clerk instance (no keys); verification is tested
with locally generated RS256 keys (`backend/tests/test_clerk.py`).

1. Create a Clerk application; use a **development instance** for staging.
2. **Publishable key** (`pk_test_…`/`pk_live_…`) → `VITE_CLERK_PUBLISHABLE_KEY`
   at web build time, with `VITE_AUTH_MODE=clerk`. It is public by design.
3. **Issuer** → `CLERK_ISSUER`: the instance's Frontend API URL (shown in the
   Clerk dashboard under API keys; `https://<instance>.clerk.accounts.dev` for
   development instances, your Clerk custom domain in production).
   **JWKS** → `CLERK_JWKS_URL = <issuer>/.well-known/jwks.json`.
4. **Authorized parties** → `CLERK_AUTHORIZED_PARTIES`: every web origin that
   obtains session tokens (e.g. `https://orbit.example.com`). Configure the
   same origins as allowed origins in Clerk.
5. **Secret key** (`sk_…`) stays on the backend only (`CLERK_SECRET_KEY`); the
   web app refuses to start if a secret key appears in `VITE_CLERK_PUBLISHABLE_KEY`.

What the API verifies on every request (`backend/app/auth/clerk.py`): bearer
token from `Authorization` only; RS256 signature with a key from the JWKS
(cached, refreshed on an unknown `kid` with a rate limit); `exp`/`nbf`/`iat`
with ≤ 30 s leeway; `iss == CLERK_ISSUER`; `azp ∈ CLERK_AUTHORIZED_PARTIES`;
`sub` present. Every failure returns the same `401`. Users and their personal
workspace are provisioned idempotently on first request.

## 7. Model, embedding and search providers

- **Anthropic:** `LLM_PROVIDER=anthropic`, `LLM_API_KEY=…`; per-role models via
  `PLANNER_MODEL`/`SYNTHESIS_MODEL`/`VERIFICATION_MODEL` (defaults in
  `app/providers/registry.py`). **OpenAI:** `LLM_PROVIDER=openai`, `LLM_API_KEY`,
  `LLM_MODEL`. **OpenAI-compatible:** additionally `LLM_BASE_URL`.
- **Embeddings:** `local` needs the `local-ml` extra (in the image by default)
  and outbound access to download model weights once (or pre-seed
  `STORAGE_DIR/models`); remote providers need `EMBEDDING_API_KEY`. The
  dimension is fixed at 384.
- **Search:** `WEB_SEARCH_PROVIDER=brave` + `WEB_SEARCH_API_KEY`; academic search
  uses arXiv and Semantic Scholar (`SEMANTIC_SCHOLAR_API_KEY` optional). URL
  extraction goes through the SSRF-guarded client (public addresses only, DNS
  pinning, size/time limits).
- **Egress:** the worker needs outbound HTTPS to the configured model and search
  providers and to public web pages (URL extraction); the API needs outbound
  HTTPS only to the Clerk JWKS URL. Restrict egress to these where the platform
  allows.
- With a live provider, objectives, evidence and document excerpts are sent to
  that provider ([known limitations](known-limitations.md)).

## 8. Worker

- Command: `python -m app.workers` (image: same as the API, different command).
- Scale by running more workers: jobs are claimed with `FOR UPDATE SKIP LOCKED`.
- `SIGTERM` stops claiming and lets the current job finish; give the container a
  grace period longer than a typical node (Compose: 60 s). A job interrupted
  harder than that is resumed by the next worker (§11).
- Needs the same `STORAGE_DIR` as the API (uploads) and the same database.
- No inbound port; health is process liveness. Watch the logs for
  `worker started` and job outcomes.

## 9. Production topology

```mermaid
flowchart LR
  B(["Browser"]) -->|HTTPS| CDN["Static host / CDN<br/>web build (SPA fallback)"]
  B -->|HTTPS · REST + SSE| LB["TLS proxy / load balancer"]
  LB --> API["API container(s)<br/>orbit-backend"]
  W["Worker container(s)<br/>orbit-backend · python -m app.workers"]
  API --> PG[("Managed PostgreSQL<br/>+ pgvector")]
  W --> PG
  API --- FS[("Shared storage<br/>STORAGE_DIR")]
  W --- FS
  W -->|HTTPS egress| EXT["Model · search · web"]
  API -.->|JWKS| CL["Clerk"]
  B -.->|sign-in| CL
```

- **Web:** any static host with SPA fallback to `index.html` and long-lived
  caching for `/assets/*` (or the `orbit-web` image behind the proxy). Send
  `Content-Security-Policy: frame-ancestors 'none'` and the other headers in
  `frontend/nginx.conf`; the CSP itself is a build-time meta tag tied to the
  API origin.
- **API:** the `orbit-backend` image, ≥ 2 replicas behind a TLS-terminating
  proxy; stateless. Rate limits are per instance (known limitation).
- **Worker:** the same image with `python -m app.workers`; scale by count.
- **Database:** managed PostgreSQL with pgvector — for example Supabase, Neon
  or Amazon RDS / Aurora PostgreSQL (all offer pgvector; check the version, §3).
  Private networking, TLS, automated backups / PITR.
- **Storage:** a volume shared by API and workers (e.g. a network file system).
  Object storage is not implemented yet.
- **Migrations:** a one-off job with the same image before each rollout (§4).
- **Secrets:** injected as environment variables from the platform's secret
  manager; never baked into images (build arguments are only the public
  `VITE_*` values, `EXTRAS` and `ORBIT_GIT_SHA`).
- **CORS:** `CORS_ALLOWED_ORIGINS` = the exact web origin(s) (scheme + host +
  port, no path, no `*`); credentials are not used (bearer tokens).
- **TLS:** terminate at the proxy/CDN, redirect HTTP to HTTPS and send HSTS
  there; set `FORWARDED_ALLOW_IPS` to the proxy's address range; use HTTPS
  `VITE_API_BASE_URL`; Clerk issuer and JWKS must be HTTPS (enforced).

## 10. SSE through a reverse proxy

`GET /api/research/{id}/stream` is a long-lived `text/event-stream` response.
The API already sends `Cache-Control: no-cache`, `X-Accel-Buffering: no`, a
`retry: 3000` hint and a `heartbeat` event every 15 s; the client reconnects
with `Last-Event-ID` and the server replays from persisted events, so a
dropped connection loses nothing. The proxy must:

- **not buffer** the response (nginx honours `X-Accel-Buffering: no`; set
  `proxy_buffering off` anyway) and **not compress** `text/event-stream`;
- keep idle/read timeouts **above the 15 s heartbeat** (60–300 s is typical;
  many load balancers default to 60 s, which is enough);
- speak HTTP/1.1 to the upstream with keep-alive (or HTTP/2 to the client).

```nginx
location /api/research/ {
    proxy_pass http://orbit_api;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_cache off;
    gzip off;
    proxy_read_timeout 300s;
    proxy_send_timeout 300s;
}
```

## 11. Recovery semantics

- **Worker crash mid-run:** the job's lease (120 s, renewed while running)
  expires; any worker claims it again (attempt + 1) and the research graph
  **resumes from the last LangGraph checkpoint** — tested by killing a worker
  inside `verify_claims` (`backend/tests/db/test_recovery_db.py`, no duplicated
  evidence or claims). The node that was running restarts from its beginning.
- **Exhausted attempts:** after 3 attempts the job fails, the task becomes
  `failed` with `worker_lost` (or the handler's safe error code) and a
  `task.failed` event; the UI shows the code. Start a new task to retry.
- **Terminal outcomes are not retried:** a run that ends without a validated
  report (e.g. the report guardrails still fail after the one repair attempt →
  stop reason `guardrail_failed`) finishes the task as `failed` and completes
  its job; an upload that cannot be parsed ends as document `failed` with a
  safe `error_code`.
- **Cancellation:** queued tasks cancel immediately; running ones stop at the
  next node boundary.
- **API restart:** stateless; SSE clients reconnect and replay from
  `Last-Event-ID`. A page reloaded mid-run shows the persisted state and
  continues live (Playwright `stale-state.spec.ts`).
- **Database restore:** see §5; restoring the `langgraph` schema is what allows
  runs that were in flight at backup time to resume.

## 12. Production checklist

- `APP_ENV=production`. Start-up is refused (API and worker; `backend/tests/test_config.py`)
  when: `DEV_AUTH_ENABLED=true`; `CLERK_ISSUER`, `CLERK_JWKS_URL` or
  `CLERK_AUTHORIZED_PARTIES` is missing; the Clerk issuer or JWKS URL is not
  HTTPS; `CORS_ALLOWED_ORIGINS` contains `*`; a secret still holds `CHANGE_ME`
  (including the unset default database password); `EMBEDDING_DIMENSIONS` does
  not match the schema.
- API docs (`/api/docs`, `/api/openapi.json`) are disabled in production.
- No secret in any `VITE_*` value (only `VITE_CLERK_PUBLISHABLE_KEY`, the API
  origin, the auth mode, dev ids and the upload limit exist; the app rejects
  `sk_…` keys). The backend never reads `VITE_*` variables.
- Secrets come from the platform's secret manager; rotate any key that was
  ever pasted into chat, logs or a ticket.
- Run `scripts/scan-secrets.sh` locally; CI also runs gitleaks on the full history.
- Containers run as non-root (`orbit` uid 10001; nginx uid 101); application
  code in the image is not writable by the runtime user.
- Live research with a model key is labelled `live`; deterministic output is
  always labelled and must not be presented as real research.
