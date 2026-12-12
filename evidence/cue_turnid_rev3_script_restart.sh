#!/usr/bin/env bash
set -euo pipefail
HOST=<redacted-host>  # redacted for delivery repo; executed payload identical except this line
KEY=$HOME/.ssh/id_ed25519
SSH="ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20"
echo "restart_started_at=$(date -u +%FT%T+00:00)"
echo '$ ssh <host> cd /opt/amos && docker compose restart amos-api worker'
$SSH $HOST 'cd /opt/amos && docker compose restart amos-api worker' 2>&1
echo "restart_exit=$?"
sleep 5
echo '$ ssh <host> cd /opt/amos && docker compose ps --format "{{.Name}} {{.State}}"'
$SSH $HOST 'cd /opt/amos && docker compose ps --format "{{.Name}} {{.State}}"'
echo '$ ssh <host> for i in 1..6; curl -fsS http://127.0.0.1:8080/health'
$SSH $HOST 'for i in 1 2 3 4 5 6; do curl -fsS http://127.0.0.1:8080/health && break || sleep 5; done'; echo
echo "restart_finished_at=$(date -u +%FT%T+00:00)"
