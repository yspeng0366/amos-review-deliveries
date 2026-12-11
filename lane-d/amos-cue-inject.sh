#!/bin/bash
# AMOS Cue credential injection + real verification. Run as root ON the VPS.
# R10.3 Fix3, Lane D Revision 3: hidden read, key via stdin only (never argv,
# never child env, never history/log/temp file), atomic .env replace 600,
# .env type/owner/mode/symlink checks, explicit failure report + rollback.
# Usage: amos-cue-inject.sh [--rollback /root/amos-backups/env.<ts>.bak]
set -euo pipefail
umask 077
# Paths default to production. Overrides exist ONLY for isolated
# fault-injection tests (temp dirs + stubbed docker/curl); a
# production invocation must not set them. Caller already needs
# root on the VPS, so this grants no new privilege.
AMOS_DIR="${AMOS_CUE_AMOS_DIR:-/opt/amos}"
BACKUP_DIR="${AMOS_CUE_BACKUP_DIR:-/root/amos-backups}"
VERIFY_SCRIPT="${AMOS_CUE_VERIFY_SCRIPT:-/root/amos-cue-verify.py}"
LOG_PATH="${AMOS_CUE_LOG:-/root/amos-cue-verify.log}"
HEALTH_URL="${AMOS_CUE_HEALTH_URL:-http://127.0.0.1:8080/health}"
EXPECTED_OWNER="${AMOS_CUE_EXPECTED_OWNER:-root}"
EXPECTED_UID="${AMOS_CUE_EXPECTED_UID:-0}"
cd "$AMOS_DIR"
BACKUP=""

report_state() {
  echo "== state =="
  docker ps --format '{{.Names}}|{{.Status}}' 2>/dev/null | grep amos || true
  curl -s -m 5 "$HEALTH_URL" || echo "health: unreachable"
  echo
  if [ -n "$BACKUP" ]; then
    echo "backup: $BACKUP"
    echo "rollback: amos-cue-inject.sh --rollback $BACKUP"
    echo "then revoke the amos-vps key in Manus settings."
  fi
}
fail() { echo "FAILED: $1" >&2; report_state; exit 3; }

auto_rollback() {
  # Restore this run's backup atomically; only api/worker recreated.
  # Never touches DB/Redis/object-storage volumes.
  echo "auto-rollback from $BACKUP"
  local tmp
  tmp=$(mktemp "$AMOS_DIR/.env.tmp.XXXXXX") || return 1
  chmod 600 "$tmp"
  cat "$BACKUP" > "$tmp" || { rm -f "$tmp"; return 1; }
  mv -f "$tmp" .env || return 1
  chmod 600 .env || return 1
  docker compose up -d amos-api worker || return 1
  echo "auto-rollback done: .env restored, api/worker recreated"
}
# Exit codes: 3 definitive failure (config rolled back), 4 waiting,
# 5 outcome_unknown (both preserved verbatim from verifier, config
# kept), 6 rollback/recovery failure (distinct, manual recovery).
fail_with_rollback() {
  local code="${2:-3}"
  echo "FAILED: $1" >&2
  if [ -n "$BACKUP" ] && auto_rollback; then
    report_state
    exit "$code"
  else
    echo "ROLLBACK FAILED backup=$BACKUP" >&2
    report_state
    exit 6
  fi
}

check_env_file() {
  [ -L .env ] && fail ".env is a symlink; refusing"
  [ -f .env ] || fail ".env is not a regular file; refusing"
  local owner mode
  owner=$(stat -c '%U' .env); mode=$(stat -c '%a' .env)
  [ "$owner" = "$EXPECTED_OWNER" ] || fail ".env owner is $owner, expected $EXPECTED_OWNER; refusing"
  if [ "$mode" != "600" ]; then
    echo ".env mode $mode -> fixing to 600"; chmod 600 .env
  fi
  echo ".env check ok: regular file, owner $EXPECTED_OWNER, mode 600, not a symlink"
}

if [ "${1:-}" = "--rollback" ]; then
  SRC="${2:-}"
  [ -n "$SRC" ] && [ -f "$SRC" ] && [ ! -L "$SRC" ] || fail "rollback source invalid"
  check_env_file
  TMP=$(mktemp "$AMOS_DIR/.env.tmp.XXXXXX"); chmod 600 "$TMP"
  cat "$SRC" > "$TMP"; mv -f "$TMP" .env; chmod 600 .env
  echo "restored $SRC -> $AMOS_DIR/.env (atomic, 600)"
  docker compose up -d amos-api worker || { echo "ROLLBACK FAILED backup=$SRC" >&2; report_state; exit 6; }
  report_state; echo "rollback done; DB/object-storage volumes untouched."
  exit 0
fi

check_env_file
TS=$(date +%Y%m%d-%H%M%S)
mkdir -p "$BACKUP_DIR" && chmod 700 "$BACKUP_DIR"
BACKUP="$BACKUP_DIR/env.$TS.bak"
# Collision (same-second rerun) must never overwrite an earlier backup.
n=0
while [ -e "$BACKUP" ] || [ -e "$BACKUP_DIR/docker-compose.$TS.bak" ]; do
  n=$((n+1)); TS="$TS.$n"; BACKUP="$BACKUP_DIR/env.$TS.bak"
done
cp -a .env "$BACKUP"
cp -a docker-compose.yml "$BACKUP_DIR/docker-compose.$TS.bak"
chmod 600 "$BACKUP"
echo "backup: $BACKUP (+ compose)"

DUP=$(grep -c '^MANUS_API_KEY=' .env || true)
[ "$DUP" -le 1 ] || fail "duplicate MANUS_API_KEY definitions ($DUP); refusing"
printf 'Paste the new Manus API Key (hidden, then Enter): '
read -r -s K; echo
if [ ${#K} -lt 20 ] || printf '%s' "$K" | grep -q '[[:space:]]'; then
  unset K; fail "key looks empty/invalid; nothing changed"
fi
# Key travels ONLY on stdin into python; not argv, not environment.
set +e
printf '%s\n' "$K" | python3 -c '
import os, sys, tempfile
key = sys.stdin.readline().rstrip("\n")
assert len(key) >= 20 and not any(c.isspace() for c in key)
amos_dir, expected_uid = sys.argv[1], int(sys.argv[2])
path = os.path.join(amos_dir, ".env")
fd0 = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)  # TOCTOU: refuse symlink at open
st = os.fstat(fd0)
import stat as _stat
assert _stat.S_ISREG(st.st_mode), ".env not regular file"
assert st.st_uid == expected_uid, ".env owner mismatch"
with os.fdopen(fd0) as _f:
    lines = _f.read().splitlines()
assert sum(1 for ln in lines if ln.startswith("MANUS_API_KEY=")) <= 1, \
    "duplicate MANUS_API_KEY definitions"
out, done = [], False
for ln in lines:
    if ln.startswith("MANUS_API_KEY="):
        out.append("MANUS_API_KEY=" + key); done = True
    else:
        out.append(ln)
if not done:
    out.append("MANUS_API_KEY=" + key)
replaced = False
tmp = None
try:
    fd, tmp = tempfile.mkstemp(dir=amos_dir, prefix=".env.tmp.")
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(out) + "\n"); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)  # atomic, same filesystem
    replaced = True
    os.chmod(path, 0o600)
    dfd = os.open(amos_dir, os.O_DIRECTORY)
    try: os.fsync(dfd)
    finally: os.close(dfd)
except BaseException as e:
    if tmp:
        try: os.unlink(tmp)
        except OSError: pass
    # exit 10 = replace already happened (caller must auto-rollback);
    # exit 11 = failed before replace (original config unchanged)
    print(f".env write failed replaced={replaced}: {type(e).__name__}")
    sys.exit(10 if replaced else 11)
print(".env updated atomically, mode 600 (value not shown)")
' "$AMOS_DIR" "$EXPECTED_UID"
rc=$?
set -e
if [ "$rc" -eq 10 ]; then unset K; fail_with_rollback ".env replaced then write step failed"; fi
if [ "$rc" -ne 0 ]; then unset K; fail "writing .env before replace; original unchanged"; fi
unset K
check_env_file

docker compose up -d amos-api worker || fail_with_rollback "compose up amos-api worker"
ok=""
for _ in $(seq 1 30); do
  if curl -sf -m 3 "$HEALTH_URL" >/dev/null; then ok=1; break; fi
  sleep 2
done
[ -n "$ok" ] || fail_with_rollback "api health did not recover in 60s"
report_state
LOG="$LOG_PATH"
[ -L "$LOG" ] && fail "log path is a symlink; refusing"
if [ -e "$LOG" ]; then [ -f "$LOG" ] || fail "log path not a regular file"; fi
touch "$LOG"; chmod 600 "$LOG"
echo "== real Cue verification =="
set +e
python3 "$VERIFY_SCRIPT" 2>&1 | tee "$LOG"
rc=${PIPESTATUS[0]}
set -e
echo "verify exit=$rc log=$LOG"
# Failure policy: exit 3 = definitive failure -> auto-rollback config.
# exit 4/5 = waiting/outcome_unknown -> KEEP key+config, original task
# may still exist; recovery needs the key, and the verifier's exact
# exit code is preserved for the caller/orchestrator. Any other
# nonzero is likewise preserved with config kept (unknown semantics
# must not trigger blind rollback). Rollback failure exits 6.
# Never delete DB/Redis/Silo.
revert_failed=""
if grep -q "REGISTRY REVERT FAILED" "$LOG"; then
  revert_failed=1
  echo "WARNING: registry revert failed; PROVISIONAL may remain, see log" >&2
fi
if [ "$rc" -eq 3 ]; then
  if [ -n "$revert_failed" ]; then
    fail_with_rollback "verification definitively failed AND registry revert failed; manual registry recovery required (see log)" 6
  fi
  fail_with_rollback "verification definitively failed (see log)"
elif [ "$rc" -ne 0 ]; then
  echo "FAILED: verification waiting/unknown exit=$rc; config kept for recovery, do NOT re-inject or resubmit" >&2
  report_state
  exit "$rc"
fi
echo "ALL DONE"
