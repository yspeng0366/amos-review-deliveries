#!/usr/bin/env bash
set -euo pipefail
HOST=<redacted-host>  # redacted for delivery repo; executed payload identical except this line
KEY=$HOME/.ssh/id_ed25519
SSH="ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20"
echo "collected_at=$(date -u +%FT%T+00:00)"
echo '$ ssh <host> cd /opt/amos && docker compose ps --format "{{.Name}} {{.State}}"'
$SSH $HOST 'cd /opt/amos && docker compose ps --format "{{.Name}} {{.State}}"'
echo '$ ssh <host> curl -fsS http://127.0.0.1:8080/health'
$SSH $HOST 'curl -fsS http://127.0.0.1:8080/health'; echo
echo '$ ssh <host> cd /opt/amos && sha256sum app/adapters/base.py app/adapters/manus_cue.py app/tasks.py'
$SSH $HOST 'cd /opt/amos && sha256sum app/adapters/base.py app/adapters/manus_cue.py app/tasks.py'
echo '$ sha256sum <patch-worktree>/app/adapters/base.py <patch-worktree>/app/adapters/manus_cue.py <patch-worktree>/app/tasks.py'
cd ~/workspace/amos-turnid-wt && sha256sum app/adapters/base.py app/adapters/manus_cue.py app/tasks.py
echo '$ git -C <patch-worktree> rev-parse HEAD'
git -C ~/workspace/amos-turnid-wt rev-parse HEAD
