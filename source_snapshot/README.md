# AMOS / Relay Hub

Current state (full project, 2026-12-10): Agent Registry + Adapter SDK
(manual handoff, mock, and the Manus/Cue REST adapter), task
infrastructure (state machine, leases/fencing, idempotency), artifact
store with hash verification, Redis Streams queue + worker, the Muse
coordinator, full API + admin UI, and a six-service Docker Compose
stack. All seeded agents start `unverified`; the cue entry is bound to
the Manus API via a secret_ref (`env:MANUS_API_KEY`) — the key itself is
never stored in AMOS. Cue communication was verified live at connector
level on 2026-12-10; Today（国内版）, Hark and 小豆 are recorded blocked
by official product limits (see docs/agent-capability-matrix.md).
Docs: docs/api.md, docs/coordinator-guide.md, docs/security.md,
docs/deployment.md, docs/manus-cue-status-mapping.md.

## Production deployment boundary

The only complete production stack is the repository-root `docker-compose.yml`;
follow `docs/deployment.md` and `docs/m2-1d-g-vps-deployment.md`. Caddy binds
only to VPS `127.0.0.1:8080` and is reached through an SSH tunnel. PostgreSQL,
Redis, Silo, API and Worker have no host-published ports. `/health`, `/ready`
and `/admin` are not Bearer-authenticated and must stay behind loopback access.

Keep host `.env` mode `0600`; never commit it or copy it into the image.
Leave `MANUS_API_KEY` empty unless separately authorized. First deployment
order: wait for healthy base services, create the S3 bucket, run Alembic
migrations and seed, then start API, Worker and Caddy. Do not start the API
first; its startup handler calls `create_all`.

`docker-compose.app.yml` and `infra/docker-compose.yml` are deprecated
split-stack references, not the current VPS production stack. The Silo engine
retains the compatibility service name `minio` in Compose.

## Run locally
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# REQUIRED: configure the admin token before starting the app.
# Generate a random value and export it — do NOT commit it, do NOT paste it
# into chat or code. If this variable is unset or left as a placeholder,
# the app still starts for /health and /ready, but every business endpoint
# refuses to serve (503, fail closed).
export ADMIN_BOOTSTRAP_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"

DATABASE_URL="sqlite:///./amos.db" .venv/bin/python -m app.seed   # seeds 9 agents + writes app/cards/*.json
DATABASE_URL="sqlite:///./amos.db" .venv/bin/uvicorn app.api:app --port 8000

# Call business endpoints with the token:
curl -H "Authorization: Bearer $ADMIN_BOOTSTRAP_TOKEN" http://127.0.0.1:8000/agents

.venv/bin/python -m pytest -q
```

For production VPS startup, from the repository root:

```bash
docker compose config --quiet
docker compose build
docker compose up -d postgres redis minio
# Wait for healthy services, create the amos-artifacts bucket, then:
docker compose run --rm --no-deps amos-api alembic upgrade head
docker compose run --rm --no-deps amos-api python -m app.seed
# Only after migration and seed succeed:
docker compose up -d amos-api worker caddy
```

Establish an SSH tunnel from the authorized client with
`ssh -N -L 18080:127.0.0.1:8080 <SSH_USER>@<VPS_IP>`, then use
`http://127.0.0.1:18080`. `.env.example` contains placeholders only.

## Layout
- `app/models.py` — DB models (agents, agent_capabilities, audit_log, manual_handoffs)
- `app/registry.py` — Registry service: register / update / disable / revoke / status / capabilities, validated against `schemas/agent-manifest.schema.json`
- `app/auth.py` — Admin Bearer auth (constant-time compare, fail closed when unconfigured)
- `app/adapters/base.py` — Adapter SDK interface; unsupported capabilities return a standard `unsupported` result, never fake success
- `app/adapters/manual_handoff.py` — T0 human handoff: task card out, human-returned result in (DB-persisted)
- `app/adapters/mock_api.py` — Simulated cloud agent for end-to-end flow verification (mock only)
- `app/seed_data.py` / `app/seed.py` — 10 initial agents, all unverified (xiaodou is independent of doubao)
- `app/cards/*.json` — Per-agent connector capability cards (test_status: unverified)
- `app/tasks.py` / `app/task_state.py` — Task service + 16-state machine (leases, fencing, idempotency)
- `app/coordinator.py` — Muse coordinator (plan / run / synthesize; required agents enforced, blocked agents never substituted)
- `app/artifacts.py` / `app/storage.py` — Artifact registry; local or MinIO storage; verified only when AMOS hashed the bytes
- `app/queue.py` / `app/worker.py` — Redis Streams (or in-memory) queue + worker
- `app/adapters/manus_cue.py` — Manus API v2 adapter for Cue Agents (Mock-tested; live-verified at connector level)
- `migrations/` — Alembic revisions 001–005; current head is `005`
- `schemas/` — Original protocol schemas from the deployment kit (unchanged)
- `infra/` — Caddyfile plus deprecated reference Compose; not the production stack

Production target: PostgreSQL (DATABASE_URL=postgresql+psycopg://...). SQLite is local dev/test only.

Database verification status (M2-0, completed): Alembic configuration is complete
(`alembic.ini` + `migrations/env.py`), and migration 001 has been verified against a
disposable PostgreSQL 16 test database — `alembic upgrade head`, `downgrade base`,
re-upgrade, and `alembic check` (no drift between models and migrated schema) all
passed, and PostgreSQL integration tests (`tests/test_postgres_integration.py`,
guarded by a `_test` database name check plus `AMOS_PG_TEST_ALLOW_RESET=YES`) pass.
This is verification against a throwaway local test database only: it is NOT a
production deployment acceptance, no production database or VPS has been touched.
