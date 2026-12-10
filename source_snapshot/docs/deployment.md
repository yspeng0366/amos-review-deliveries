# Deployment, Upgrade, Backup & Restore

## Topology

The repository-root `docker-compose.yml` is the production stack: six services on a private Docker bridge. Only Caddy publishes a host port, bound to `127.0.0.1:8080` on the VPS. PostgreSQL, Redis, Silo, API, and Worker have no host-published ports. A client connects through SSH local forwarding (`127.0.0.1:18080` → VPS `127.0.0.1:8080`). Caddy has `auto_https off` and `admin off`.

| Service | Role | Persistence / exposure |
|---|---|---|
| postgres (`16.16`) | Source of truth for registry, tasks, events, Artifact metadata and audit | `postgres_data`; no host port |
| redis (`7.4.12-alpine`) | Streams wake-up/delivery only; losing Redis does not lose task state | `redis_data`; no host port |
| minio service (Silo `RELEASE.2026-12-07T07-00-00Z`) | S3-compatible Artifact bytes | `minio_data`; no host port |
| amos-api | FastAPI and admin UI | no host port |
| worker | `python -m app.worker`; leases and drives tasks | no host port |
| caddy (`2.11.9`) | HTTP reverse proxy to `amos-api:8000` behind the SSH tunnel | VPS `127.0.0.1:8080` only |

The service retains the name `minio` and `MINIO_*` variables for application compatibility; the actual engine is Silo. The API and Worker must use the same endpoint, bucket, and credentials. `/health`, `/ready`, and `/admin` are not application-authenticated, so the loopback binding and SSH tunnel are a security boundary, not an optional convenience.

Six container memory ceilings total 1344 MiB. On a small VPS, monitor disk and memory headroom; container limits do not guarantee the host can tolerate arbitrary concurrent uploads or unrelated workloads.

## First deployment

1. Verify the SSH host key through an independent trusted channel. Use the repository-root Compose file only. Keep the host `.env` mode `0600`; never commit it or copy it into the image. Leave `MANUS_API_KEY` empty unless separately authorized.
2. Run `docker compose config --quiet` and inspect the rendered service ports before creating containers. Build the pinned Python application image with `docker compose build`.
3. Start only the base services: `docker compose up -d postgres redis minio`. Wait until PostgreSQL, Redis, and Silo are healthy. Verify the Silo health check against the pinned image; if it fails, preserve the error and validate a supported replacement check rather than bypassing health gating.
4. Create the private S3 bucket `amos-artifacts` using the approved S3 acceptance procedure, which reads credentials from the container environment and must not print them. Verify S3 PUT/GET/DELETE and SHA-256 before depending on the bucket.
5. Run migrations and seed before any API or Worker process starts:

   ```bash
   docker compose run --rm --no-deps amos-api alembic upgrade head
   docker compose run --rm --no-deps amos-api python -m app.seed
   ```

   Confirm Alembic head is `005`. Do not use `tests/test_postgres_integration.py` against production; its fixture truncates tables and is restricted to disposable `_test` databases.
6. Only after migration and seed succeed, start the application: `docker compose up -d amos-api worker caddy`.
7. On the authorized client, open an SSH tunnel:

   ```bash
   ssh -N -L 18080:127.0.0.1:8080 <SSH_USER>@<VPS_IP>
   ```

   Check `http://127.0.0.1:18080/health`, `/ready`, and `/admin`. Never publish those routes directly to the Internet.

## Upgrade and failure handling

Back up PostgreSQL and Silo data before an upgrade. Review the migration path, build/pull only the approved pinned images, run `alembic upgrade head`, and then restart API and Worker. Confirm health and verify one safe internal/manual-handoff flow; do not treat Mock dispatch as a real external integration.

If startup or migration fails, stop the affected services and preserve all volumes and logs for diagnosis. **Do not delete or recreate the database, named volumes, or deployment directory to clear an error.** `docker compose down` without `-v` preserves named volumes, but use it only when needed and after confirming the target project. Never run `docker compose down -v` as a routine rollback. For a failed migration, keep the database intact and restore only from a verified backup after reviewing the exact recovery plan.

Migration `005` widens a column; its downgrade can fail if newer millisecond timestamps exist. Do not downgrade production blindly. Prefer a compatible application rollback; if data/schema recovery is needed, take a database backup first and use the reviewed restore procedure.

## Backup and restore

- PostgreSQL: create a logical dump with `pg_dump` and store it encrypted and access-restricted. Example: `docker compose exec -T postgres pg_dump -U amos -d amos > /secure/backup/amos.sql`.
- Silo: back up or mirror the `minio_data` volume using an approved, tested process. Artifact metadata is in PostgreSQL, so a complete restore requires both halves.
- Redis is delivery state, not the source of truth; task state is persisted in PostgreSQL.
- Treat `.env` as a secret. Back it up only into encrypted storage, separately from ordinary logs and source archives.
- Restore into a controlled stack, restore the database and Silo data, then verify `/ready`, an Artifact download and hash, and the Alembic version before routing clients to it.

## Runtime recovery notes

- A Worker restart re-queues eligible persisted tasks; fencing prevents stale owners from writing after takeover.
- Redis loss does not erase task state; the database remains authoritative.
- An `unknown` external outcome requires provider-side verification before any resend. Do not invoke real Manus/Cue APIs during deployment acceptance.
- Docker may enable host IPv4 forwarding for bridge networking. Record this runtime behavior separately from persistent sysctl/UFW configuration and inspect firewall rules; do not weaken the host firewall or modify existing proxy services to accommodate AMOS.

## Legacy Compose files

`docker-compose.app.yml` and `infra/docker-compose.yml` are legacy split-stack artifacts retained for reference only. The current VPS deployment uses the repository-root `docker-compose.yml`; do not combine the files or expose additional ports.
