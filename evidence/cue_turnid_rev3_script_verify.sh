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
echo '$ ssh <host> grep -n turn_id=self._turn_id /opt/amos/app/adapters/manus_cue.py; grep -n "turn_id.*getattr(busy" /opt/amos/app/tasks.py'
$SSH $HOST 'grep -n "turn_id=self._turn_id" /opt/amos/app/adapters/manus_cue.py; grep -n "turn_id.*getattr(busy" /opt/amos/app/tasks.py'
echo '$ sha256sum evidence/cue_turnid_rev3_isolated_proof.py'
sha256sum ~/workspace/amos-turnid-rev3-wt/evidence/cue_turnid_rev3_isolated_proof.py
echo '$ ssh <host> docker exec -i amos-amos-api-1 python3 - < evidence/cue_turnid_rev3_isolated_proof.py'
$SSH $HOST 'docker exec -i amos-amos-api-1 python3 -' < ~/workspace/amos-turnid-rev3-wt/evidence/cue_turnid_rev3_isolated_proof.py
echo "isolated_proof_exit=$?"
