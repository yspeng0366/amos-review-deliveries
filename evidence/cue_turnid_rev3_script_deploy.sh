#!/usr/bin/env bash
set -euo pipefail
HOST=<redacted-host>  # redacted for delivery repo; executed payload identical except this line
KEY=$HOME/.ssh/id_ed25519
SSH="ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20"
TS=$(date +%Y%m%d-%H%M%S)
echo "redeploy_started_at=$(date -u +%FT%T+00:00) TS=$TS"
echo '$ ssh <host> cd /opt/amos && mkdir -p backups/turnid-redeploy-TS/... && cp <3 files> && echo BACKUP=...'
$SSH $HOST "cd /opt/amos && mkdir -p backups/turnid-redeploy-$TS/app/adapters && cp app/adapters/base.py app/adapters/manus_cue.py backups/turnid-redeploy-$TS/app/adapters/ && cp app/tasks.py backups/turnid-redeploy-$TS/app/ && sha256sum backups/turnid-redeploy-$TS/app/adapters/base.py backups/turnid-redeploy-$TS/app/adapters/manus_cue.py backups/turnid-redeploy-$TS/app/tasks.py && echo BACKUP=/opt/amos/backups/turnid-redeploy-$TS"
echo '$ scp <patch>/app/adapters/base.py <patch>/app/adapters/manus_cue.py <host>:/opt/amos/app/adapters/'
scp -i $KEY -o IdentitiesOnly=yes -v ~/workspace/amos-turnid-wt/app/adapters/base.py ~/workspace/amos-turnid-wt/app/adapters/manus_cue.py $HOST:/opt/amos/app/adapters/ 2>&1 | grep -E '^(Transferred|Bytes|scp:)' || true
echo '$ scp <patch>/app/tasks.py <host>:/opt/amos/app/'
scp -i $KEY -o IdentitiesOnly=yes -v ~/workspace/amos-turnid-wt/app/tasks.py $HOST:/opt/amos/app/ 2>&1 | grep -E '^(Transferred|Bytes|scp:)' || true
echo '$ ssh <host> cd /opt/amos && sha256sum app/adapters/base.py app/adapters/manus_cue.py app/tasks.py'
$SSH $HOST 'cd /opt/amos && sha256sum app/adapters/base.py app/adapters/manus_cue.py app/tasks.py'
echo '$ ssh <host> cd /opt/amos && docker compose up -d --build amos-api worker'
$SSH $HOST 'cd /opt/amos && docker compose up -d --build amos-api worker' 2>&1
echo "compose_exit=$?"
sleep 5
echo '$ ssh <host> cd /opt/amos && docker compose ps --format "{{.Name}} {{.State}}"'
$SSH $HOST 'cd /opt/amos && docker compose ps --format "{{.Name}} {{.State}}"'
echo '$ ssh <host> for i in 1..6; curl -fsS http://127.0.0.1:8080/health'
$SSH $HOST 'for i in 1 2 3 4 5 6; do curl -fsS http://127.0.0.1:8080/health && break || sleep 5; done'; echo
echo "redeploy_finished_at=$(date -u +%FT%T+00:00) DEPLOY_TS=$TS"
