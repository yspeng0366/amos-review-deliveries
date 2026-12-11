"""Lane F (on Lane A Revision4): MCP Gateway + OAuth 2.1 (non-production, isolated).

Rev2 closure vs Lane A review section 3:
- Durable OAuth state in SQLite (codes/access/refresh/revocation/consent
  nonces), secrets stored only as SHA-256 hashes, expiry + cleanup,
  refresh-token rotation with reuse detection (family revocation),
  restart semantics = reopen same store file.
- Real /authorize + consent page: registered-client + exact redirect_uri
  allowlist, PKCE S256 mandatory, resource + scope validation, single-use
  consent nonce bound to the authenticated subject. Subject comes only
  from an injected subject_provider (deploy binds the real user session);
  caller headers/args can never set it. No provider -> 503 fail-closed.
- OAuth subject -> Hub owner mapping: each subject maps server-side to
  (hub_principal_id, hub_token); the Hub token is selected by the access
  token's subject only. Tool arguments / caller headers naming owner,
  principal, token or Authorization are stripped, never forwarded.
- Seven-tool whitelist only; no ADMIN, no arbitrary path/URL. Path ids
  are validated + URL-quoted; body size, JSON-RPC shape and argument
  types are bounded; per-principal rate limit; per-tool timeout.
Hub remains the sole authorization decision point (owner = Hub token
principal). Real platform registration/Tunnel/identity issuance remain
behind their approval gates; nothing here is production-deployed.
"""
import asyncio, base64, fcntl, hashlib, html, json, os, re, secrets, sqlite3, tempfile, threading, time, uuid
from collections import OrderedDict, defaultdict, deque
from urllib.parse import parse_qs, quote, unquote_plus, urlencode
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

TOOLS = {
 "amos_create_task": ("POST", "/chatgpt/v1/tasks", 15, ["objective", "task_type"]),
 "amos_get_task": ("GET", "/chatgpt/v1/tasks/{task_id}", 10, ["task_id"]),
 "amos_get_task_events": ("GET", "/chatgpt/v1/tasks/{task_id}/events", 10, ["task_id"]),
 "amos_get_task_result": ("GET", "/chatgpt/v1/tasks/{task_id}/result", 10, ["task_id"]),
 "amos_list_task_artifacts": ("GET", "/chatgpt/v1/tasks/{task_id}/artifacts", 10, ["task_id"]),
 "amos_download_artifact": ("GET", "/chatgpt/v1/artifacts/{artifact_id}/download", 30, ["artifact_id"]),
 "amos_cancel_task": ("POST", "/chatgpt/v1/tasks/{task_id}/cancel", 10, ["task_id"]),
}
SCOPES = "tasks:create tasks:read-own tasks:cancel-own artifacts:read-own"
# Platform-connectivity metadata (ChatGPT custom MCP): the platform
# respects readOnlyHint; tools WITHOUT it are treated as write actions
# (confirmation prompt, and unavailable on read/fetch-only plans).
# Descriptions are action-oriented "Use this when..." per platform
# guidance; annotations must stay truthful (reads never mutate).
TOOL_META = {
 "amos_create_task": ("Create an AMOS task for Muse to execute. Use this when work must be dispatched to the Muse hub; returns the task_id to poll with amos_get_task / amos_get_task_result.",
   {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}),
 "amos_get_task": ("Get one AMOS task's current status. Use this when checking whether a dispatched task is queued, running, or finished.",
   {"readOnlyHint": True, "openWorldHint": False}),
 "amos_get_task_events": ("List progress events for one AMOS task. Use this when inspecting what happened during execution.",
   {"readOnlyHint": True, "openWorldHint": False}),
 "amos_get_task_result": ("Get the final result of a finished AMOS task. Use this after amos_get_task reports a terminal status.",
   {"readOnlyHint": True, "openWorldHint": False}),
 "amos_list_task_artifacts": ("List artifacts produced by one AMOS task. Use this before amos_download_artifact to find artifact_ids.",
   {"readOnlyHint": True, "openWorldHint": False}),
 "amos_download_artifact": ("Download one AMOS artifact (base64 + sha256). Use this to retrieve a file a task produced.",
   {"readOnlyHint": True, "openWorldHint": False}),
 "amos_cancel_task": ("Cancel one AMOS task you own. Use this only when the task should stop; cancellation of a running task is cooperative.",
   {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False}),
}
SERVER_INSTRUCTIONS = ("AMOS task hub (Muse is the orchestrator; you are a dispatched "
  "agent). Create work with amos_create_task, poll amos_get_task, read the outcome "
  "with amos_get_task_result, fetch files via amos_list_task_artifacts then "
  "amos_download_artifact. Only your own tasks are visible.")
# Rev3 A-REV2-1: required OAuth scope per tool, enforced before dispatch.
TOOL_SCOPES = {"amos_create_task": "tasks:create",
 "amos_get_task": "tasks:read-own", "amos_get_task_events": "tasks:read-own",
 "amos_get_task_result": "tasks:read-own",
 "amos_list_task_artifacts": "artifacts:read-own",
 "amos_download_artifact": "artifacts:read-own",
 "amos_cancel_task": "tasks:cancel-own"}
# Rev3 schema tightening: strict per-tool argument allowlist + JSON types.
# Mirrors Hub CreateTask (extra=forbid); anything else is rejected at the
# gateway, never forwarded on the hope Hub rejects it.
TOOL_ARGS = {
 "amos_create_task": {"objective": str, "task_type": str, "title": str,
   "required_agents": list, "payload": dict, "idempotency_key": str,
   "deadline_seconds": int},
 "amos_get_task": {"task_id": str},
 "amos_get_task_events": {"task_id": str, "limit": int, "cursor": str},
 "amos_get_task_result": {"task_id": str},
 "amos_list_task_artifacts": {"task_id": str, "limit": int, "cursor": str},
 "amos_download_artifact": {"artifact_id": str},
 "amos_cancel_task": {"task_id": str, "reason": str},
}
# Caller-controlled identity material: stripped from tool args, never forwarded.
FORBIDDEN_ARGS = {"owner", "owner_principal_id", "effective_owner", "principal",
                  "principal_id", "subject", "token", "access_token", "authorization",
                  "hub_token", "target_owner_principal_id", "url", "path", "headers"}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
MAX_BODY = 256 * 1024
MAX_FORM = 64 * 1024  # OAuth form bodies are tiny; bound before parse
MAX_DOWNLOAD = 50 * 1024 * 1024
# Lane F: MCP Streamable HTTP (2025-03-26 / 2025-06-18) + Inspector compat.
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2025-03-26"

def _h(secret): return hashlib.sha256(secret.encode()).hexdigest()

class OAuthStore:
    """Durable OAuth state. Only hashes of secrets are persisted."""
    def __init__(self, path=":memory:"):
        self._lock = threading.Lock()
        # isolation_level=None: explicit transaction control so consume /
        # rotate can run under BEGIN IMMEDIATE (cross-process write lock).
        self.db = sqlite3.connect(path, check_same_thread=False,
                                  timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS codes(hash TEXT PRIMARY KEY, client_id TEXT,
          redirect_uri TEXT, challenge TEXT, resource TEXT, subject TEXT,
          scope TEXT, exp REAL);
        CREATE TABLE IF NOT EXISTS access(hash TEXT PRIMARY KEY, subject TEXT,
          client_id TEXT, aud TEXT, scope TEXT, family TEXT, exp REAL, revoked INT DEFAULT 0);
        CREATE TABLE IF NOT EXISTS refresh(hash TEXT PRIMARY KEY, subject TEXT,
          client_id TEXT, aud TEXT, scope TEXT, family TEXT, exp REAL,
          used INT DEFAULT 0, revoked INT DEFAULT 0);
        CREATE TABLE IF NOT EXISTS consent(hash TEXT PRIMARY KEY, params TEXT,
          subject TEXT, exp REAL);
        """)
        self.db.commit()

    def _x(self, sql, args=()):
        with self._lock:
            cur = self.db.execute(sql, args); self.db.commit(); return cur

    def cleanup(self, now=None):
        now = now or time.time()
        for t in ("codes", "access", "refresh", "consent"):
            self._x(f"DELETE FROM {t} WHERE exp<?", (now,))

    def put_code(self, code, **kw):
        self._x("INSERT INTO codes VALUES (?,?,?,?,?,?,?,?)",
                (_h(code), kw["client_id"], kw["redirect_uri"], kw["challenge"],
                 kw["resource"], kw["subject"], kw["scope"], kw["exp"]))

    def _atomic(self, fn):
        """Run fn() inside BEGIN IMMEDIATE: serializes writers across
        processes/connections on the same SQLite file (busy_timeout waits).
        Rev3 A-REV2-3: single-use consume and refresh CAS are atomic."""
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                out = fn(); self.db.execute("COMMIT"); return out
            except BaseException:
                self.db.execute("ROLLBACK"); raise

    def pop_code(self, code):
        def fn():
            row = self.db.execute("SELECT * FROM codes WHERE hash=?", (_h(code),)).fetchone()
            if row:
                cur = self.db.execute("DELETE FROM codes WHERE hash=?", (_h(code),))
                assert cur.rowcount == 1
            return dict(row) if row else None
        return self._atomic(fn)

    def put_tokens(self, access, refresh, subject, client_id, aud, scope, family, aexp, rexp):
        # Rev4: pair insertion is one transaction; never a lone access or
        # lone refresh row visible to a concurrent revoke/replay.
        def fn():
            self.db.execute("INSERT INTO access VALUES (?,?,?,?,?,?,?,0)",
                (_h(access), subject, client_id, aud, scope, family, aexp))
            self.db.execute("INSERT INTO refresh VALUES (?,?,?,?,?,?,?,0,0)",
                (_h(refresh), subject, client_id, aud, scope, family, rexp))
        self._atomic(fn)

    def get_access(self, tok):
        with self._lock:
            row = self.db.execute("SELECT * FROM access WHERE hash=?", (_h(tok),)).fetchone()
        return dict(row) if row else None

    def rotate_refresh(self, refresh):
        """Returns row on first use; on reuse revokes the whole family.
        Atomic compare-and-set under BEGIN IMMEDIATE (cross-process)."""
        def fn():
            row = self.db.execute("SELECT * FROM refresh WHERE hash=?", (_h(refresh),)).fetchone()
            if not row: return None
            row = dict(row)
            if row["used"] or row["revoked"]:
                self.db.execute("UPDATE refresh SET revoked=1 WHERE family=?", (row["family"],))
                self.db.execute("UPDATE access SET revoked=1 WHERE family=?", (row["family"],))
                return {"reuse": True}
            cur = self.db.execute(
                "UPDATE refresh SET used=1 WHERE hash=? AND used=0 AND revoked=0",
                (_h(refresh),))
            assert cur.rowcount == 1
            return row
        return self._atomic(fn)

    def peek_refresh(self, refresh):
        with self._lock:
            row = self.db.execute("SELECT * FROM refresh WHERE hash=?", (_h(refresh),)).fetchone()
        return dict(row) if row else None

    def refresh_atomic(self, refresh, client_id, new_access, new_refresh, aexp, rexp):
        """Rev4 A-REV3-1: consume + reuse detection/family revocation +
        replacement mint in ONE BEGIN IMMEDIATE transaction.

        A concurrent duplicate presentation is serialized either entirely
        before this transaction (it wins; this call then sees used=1 and
        revokes the family including the winner's replacements) or
        entirely after it (same outcome mirrored). There is no window in
        which a replay revokes the family and a late insert then lands a
        live token. Wrong client_id neither consumes nor revokes.
        Returns ("ok", row) | ("reuse"|"expired"|"client_mismatch"|"unknown", None).
        """
        def fn():
            row = self.db.execute("SELECT * FROM refresh WHERE hash=?",
                                  (_h(refresh),)).fetchone()
            if not row: return ("unknown", None)
            row = dict(row)
            if client_id != row["client_id"]:
                return ("client_mismatch", None)
            if row["used"] or row["revoked"]:
                self.db.execute("UPDATE refresh SET revoked=1 WHERE family=?", (row["family"],))
                self.db.execute("UPDATE access SET revoked=1 WHERE family=?", (row["family"],))
                return ("reuse", None)
            if row["exp"] < time.time():
                return ("expired", None)
            cur = self.db.execute(
                "UPDATE refresh SET used=1 WHERE hash=? AND used=0 AND revoked=0",
                (_h(refresh),))
            assert cur.rowcount == 1
            self.db.execute("INSERT INTO access VALUES (?,?,?,?,?,?,?,0)",
                (_h(new_access), row["subject"], row["client_id"], row["aud"],
                 row["scope"], row["family"], aexp))
            self.db.execute("INSERT INTO refresh VALUES (?,?,?,?,?,?,?,0,0)",
                (_h(new_refresh), row["subject"], row["client_id"], row["aud"],
                 row["scope"], row["family"], rexp))
            return ("ok", row)
        return self._atomic(fn)

    def revoke(self, tok, client_id=None):
        """Rev4 family revoke + Lane G A-REV4-1 client-bound: only the
        owning client may revoke. Missing/wrong client_id and unknown
        token are all no-ops (route distinguishes missing client_id);
        wrong-client response must not leak token existence/ownership."""
        def fn():
            if not client_id: return False
            h = _h(tok)
            row = self.db.execute(
                "SELECT family, client_id FROM access WHERE hash=? UNION "
                "SELECT family, client_id FROM refresh WHERE hash=?", (h, h)).fetchone()
            if not row or row[1] != client_id: return False
            self.db.execute("UPDATE access SET revoked=1 WHERE family=?", (row[0],))
            self.db.execute("UPDATE refresh SET revoked=1 WHERE family=?", (row[0],))
            return True
        return self._atomic(fn)

    def put_consent(self, nonce, params, subject, exp):
        self._x("INSERT INTO consent VALUES (?,?,?,?)",
                (_h(nonce), json.dumps(params), subject, exp))

    def pop_consent(self, nonce):
        def fn():
            row = self.db.execute("SELECT * FROM consent WHERE hash=?", (_h(nonce),)).fetchone()
            if row:
                cur = self.db.execute("DELETE FROM consent WHERE hash=?", (_h(nonce),))
                assert cur.rowcount == 1
            return dict(row) if row else None
        return self._atomic(fn)

class BoundedSlidingWindow:
    """Audit Rev2: sliding-window limiter with a hard cap on key count.

    Keys are attacker-influencable (source IPs), so the key space itself
    must be bounded: expired keys are pruned (empty deques deleted), and
    when the table is full of unexpired keys a NEW key fails closed
    (rejected) instead of growing memory or evicting an active key
    (eviction would let an attacker reset their own limit by cycling
    keys). Existing keys keep their counts. Single-process state: see
    the single-worker deployment constraint in Gateway.__init__."""
    def __init__(self, limit, max_keys=4096, window=60):
        if limit < 1 or max_keys < 1: raise ValueError("limiter limit/max_keys must be >= 1")
        self.limit, self.max_keys, self.window = limit, max_keys, window
        self.hits = OrderedDict()  # key -> deque[timestamps], LRU order
        self._lock = threading.Lock()
        self._last_sweep = 0.0
    def _prune_key(self, k, now):
        q = self.hits.get(k)
        if q is None: return
        while q and q[0] < now - self.window: q.popleft()
        if not q: del self.hits[k]
    def prune(self, now=None):
        now = time.time() if now is None else now
        with self._lock:
            for k in list(self.hits): self._prune_key(k, now)
            self._last_sweep = now
    def allow(self, keys, now=None):
        """All-or-nothing: record one hit on every key iff all are under
        the limit and admitting any new keys stays within max_keys."""
        now = time.time() if now is None else now
        keys = list(dict.fromkeys(keys))
        with self._lock:
            if now - self._last_sweep >= self.window or len(self.hits) >= self.max_keys:
                for k in list(self.hits): self._prune_key(k, now)
                self._last_sweep = now
            for k in keys: self._prune_key(k, now)
            new = [k for k in keys if k not in self.hits]
            if len(self.hits) + len(new) > self.max_keys: return False
            if any(len(self.hits[k]) >= self.limit for k in keys if k in self.hits):
                return False
            for k in keys:
                self.hits.setdefault(k, deque()).append(now)
                self.hits.move_to_end(k)
            return True
    def __len__(self): return len(self.hits)


class Gateway:
    def __init__(self, hub_base="http://127.0.0.1:8080", hub_token="", resource="https://gateway.invalid/mcp",
                 issuer="https://gateway.invalid", transport=None, rate_per_min=120,
                 store=None, clients=None, subject_map=None, subject_provider=None, allowed_origins=None,
                 oauth_rate_per_min=60, stateless_compat=False,
                 heartbeat_seconds=15, rate_max_keys=4096, workers=None, lock_path=None,
                 shared_backend=None):
        self.hub_base, self.resource, self.issuer = hub_base, resource, issuer
        self.transport, self.rate = transport, rate_per_min
        # Multi-replica: shared_backend (app.gateway_shared.PgBackend)
        # moves OAuth/limiter/session state to shared PostgreSQL; each
        # replica process still runs workers=1, but N replicas on
        # different hosts behave as one. Default None = single-process
        # state + singleton flock, unchanged.
        self.shared = shared_backend
        self.store = store or (shared_backend.oauth_store()
                               if shared_backend else OAuthStore())
        # clients: {client_id: {"redirect_uris": [...],
        #   "type": "public"|"confidential",
        #   "client_secret_hash": sha256-hex (confidential only)}}
        # Lane G Rev2 (A-REV4-1): type defaults to public for back-compat;
        # a configured secret hash implies confidential. Misconfiguration
        # fails closed at construction, never silently downgrades.
        self.clients = clients or {}
        for cid, cfg in self.clients.items():
            # G-R2-1: explicit public + a configured secret hash is a
            # contradictory config; fail closed instead of silently
            # downgrading a secret-bearing client to the public path.
            if cfg.get("type") == "public" and cfg.get("client_secret_hash"):
                raise ValueError(
                    f"client {cid}: type public conflicts with client_secret_hash")
            ctype = cfg.get("type") or ("confidential" if cfg.get("client_secret_hash") else "public")
            if ctype not in ("public", "confidential"):
                raise ValueError(f"invalid client type for {cid}")
            if ctype == "confidential":
                h = cfg.get("client_secret_hash") or ""
                if not re.fullmatch(r"[0-9a-f]{64}", h):
                    raise ValueError(f"confidential client {cid} needs sha256 client_secret_hash")
            cfg["type"] = ctype
        # subject_map: {oauth_subject: {"hub_principal_id":..., "hub_token":...}}
        self.subject_map = subject_map or {}
        if hub_token and not self.subject_map:
            self.subject_map = {"chatgpt-1": {"hub_principal_id": "chatgpt-1", "hub_token": hub_token}}
        self.subject_provider = subject_provider  # callable(Request)->subject|None
        # GA-R2-1 (audit Rev3): rate-limit/session state is single-
        # process memory, so single-worker is a deployment前提, enforced
        # fail-closed three ways (the code does NOT auto-detect the
        # server's worker count):
        # 1. explicit declaration required: workers= or
        #    AMOS_GATEWAY_WORKERS must be set; missing/invalid/!=1
        #    refuses construction (unknown topology is never assumed 1);
        # 2. a process-singleton flock (default on): a second OS process
        #    constructing a Gateway on the same host fails to start,
        #    so `uvicorn --workers 4` cannot silently split state even
        #    if the declaration lies. Same-process re-construction
        #    (tests/reload) reuses the held lock;
        # 3. app.gateway_main is the only supported entrypoint and
        #    hard-codes uvicorn workers=1 with no override.
        # Cross-host replicas are NOT covered by the flock: without
        # shared_backend deploy exactly one replica; with it (shared
        # PG OAuth/limiter/session state) replicas may scale out,
        # each process still workers=1.
        if workers is None:
            declared = os.environ.get("AMOS_GATEWAY_WORKERS")
            if declared is None or declared.strip() == "":
                raise ValueError(
                    "gateway workers undeclared: set AMOS_GATEWAY_WORKERS=1 "
                    "(single-process rate limiting; fail-closed)")
            try:
                workers = int(declared)
            except ValueError:
                raise ValueError(
                    f"AMOS_GATEWAY_WORKERS must be an integer, got {declared!r}")
        if workers != 1:
            raise ValueError(
                "gateway rate limiting is single-process: workers must be 1 "
                f"(got {workers}); multi-worker needs a shared limiter backend")
        self.workers = workers
        if self.shared:
            # State is shared, so the singleton flock would wrongly
            # refuse replica #2. Fork guard still applies: a forked
            # child must not serve (its subscriber registry is a copy).
            self.lock_path = None
            self._lock_owner_pid = os.getpid()
            self._limiter = self.shared.limiter(rate_per_min, rate_max_keys,
                                                namespace="tool")
            self._oauth_limiter = self.shared.limiter(
                oauth_rate_per_min, rate_max_keys, namespace="oauth")
            self._shared_sessions = self.shared.sessions()
        else:
            self._acquire_singleton_lock(lock_path)
            self._limiter = BoundedSlidingWindow(rate_per_min, rate_max_keys)
            self._oauth_limiter = BoundedSlidingWindow(oauth_rate_per_min, rate_max_keys)
            self._shared_sessions = None
        self.oauth_rate = oauth_rate_per_min
        # Lane F sessions: sid -> {principal, protocol, seq,
        #   events: deque[(id, payload)], subscribers: set[(loop, Queue)]}
        # Shared mode: authoritative copy in PG; self.sessions holds
        # only this process's live SSE subscribers per sid.
        self.sessions = {}
        # Rev2 F-1: stateless legacy behaviour is opt-in only; the default
        # Streamable HTTP path enforces session id + negotiated version.
        self.stateless_compat = stateless_compat
        self.heartbeat_seconds = heartbeat_seconds
        self.allowed_origins = allowed_origins  # None = localhost origins only
        self.app = FastAPI(title="amos-gateway")

        @self.app.middleware("http")
        async def _fork_guard(req, call_next):
            # GA-R3-1 (audit Rev4): an instance constructed pre-fork
            # (Gunicorn preload) must not serve in forked workers:
            # limiter/session memory has split from the lock owner.
            if os.getpid() != self._lock_owner_pid:
                return JSONResponse(
                    {"error": "forked_worker_refused"}, 503)
            return await call_next(req)

        self._routes()

    # ---- OAuth core ----
    def issue_code(self, client_id, redirect_uri, code_challenge, resource, subject="chatgpt-1", scope=SCOPES):
        if resource != self.resource: raise ValueError("invalid_target")
        if subject not in self.subject_map: raise ValueError("unknown_subject")
        code = secrets.token_urlsafe(32)
        self.store.put_code(code, client_id=client_id, redirect_uri=redirect_uri,
                            challenge=code_challenge, resource=resource, subject=subject,
                            scope=scope, exp=time.time() + 300)
        return code

    def _mint(self, subject, client_id, scope, family=None):
        family = family or uuid.uuid4().hex
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.store.put_tokens(access, refresh, subject, client_id, self.resource, scope,
                              family, time.time() + 3600, time.time() + 30 * 86400)
        return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer",
                "expires_in": 3600, "scope": scope}

    def exchange(self, code, verifier, redirect_uri, resource, client_id=None):
        # Rev3 A-REV2-2: client_id is mandatory and exact-matched; omission
        # is rejected before consuming the code (no silent optional binding).
        if not client_id: raise ValueError("invalid_client")
        c = self.store.pop_code(code)  # single-use even on failure
        if not c or c["exp"] < time.time() or c["redirect_uri"] != redirect_uri \
           or resource != c["resource"] or client_id != c["client_id"]:
            raise ValueError("invalid_grant")
        digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        if not secrets.compare_digest(digest, c["challenge"]): raise ValueError("invalid_grant")
        return self._mint(c["subject"], c["client_id"], c["scope"])

    def refresh(self, refresh_token, client_id=None):
        if not client_id: raise ValueError("invalid_client")
        # Rev4 A-REV3-1: candidate replacements are generated up front but
        # only inserted inside the same transaction that consumes the old
        # token / detects reuse; they are returned only on ("ok", ...).
        access, new_refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        status, row = self.store.refresh_atomic(
            refresh_token, client_id, access, new_refresh,
            time.time() + 3600, time.time() + 30 * 86400)
        if status != "ok":
            raise ValueError("invalid_grant")
        return {"access_token": access, "refresh_token": new_refresh,
                "token_type": "Bearer", "expires_in": 3600, "scope": row["scope"]}

    def validate(self, tok):
        t = self.store.get_access(tok)
        if not t or t["revoked"] or t["exp"] < time.time() or t["aud"] != self.resource:
            return None
        return {"principal": t["subject"], "subject": t["subject"], "scope": t["scope"]}

    def revoke(self, tok, client_id=None): return self.store.revoke(tok, client_id)

    # Back-compat views for tests/inspection (bounded tables).
    @property
    def hits(self): return self._limiter.hits
    @property
    def oauth_hits(self): return self._oauth_limiter.hits

    def _rate_ok(self, principal):
        return self._limiter.allow([principal])

    def _oauth_rate_ok(self, endpoint, req, client_id=None):
        # Audit fix 2 + Rev2: per-IP always; per-client ONLY for a
        # registered client_id. An unvalidated/unknown client_id is
        # attacker-controlled and must never mint a limiter key.
        ip = req.client.host if req.client else "unknown"
        keys = [(endpoint, "ip", ip)]
        if client_id and client_id in self.clients:
            keys.append((endpoint, "client", client_id))
        return self._oauth_limiter.allow(keys)

    def _oauth_limited(self, endpoint, req, client_id=None):
        if self._oauth_rate_ok(endpoint, req, client_id): return None
        return JSONResponse({"error": "rate_limited"}, 429,
                            headers={"Retry-After": "60"})

    async def _read_limited(self, req, limit):
        # Audit fix 1: reject on declared Content-Length before reading,
        # then stream with a hard cap (chunked/lying clients cannot force
        # an unbounded in-memory body). Returns bytes or None if too big.
        cl = req.headers.get("content-length")
        if cl is not None:
            try:
                if int(cl) > limit: return None
            except ValueError:
                return None
        chunks, total = [], 0
        async for chunk in req.stream():
            total += len(chunk)
            if total > limit: return None
            chunks.append(chunk)
        return b"".join(chunks)

    async def _read_form(self, req):
        raw = await self._read_limited(req, MAX_FORM)
        if raw is None: return None
        return {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace")).items()}

    # ---- tool forwarding ----
    async def call_tool(self, name, args, principal, scope=""):
        if name not in TOOLS: return 404, {"error": "tool_not_found"}
        # Rev3 A-REV2-1: consented scope is an authorization boundary.
        if TOOL_SCOPES[name] not in (scope or "").split():
            return 403, {"error": "insufficient_scope", "required": TOOL_SCOPES[name]}
        if not isinstance(args, dict): return 422, {"error": "invalid_arguments"}
        args = {k: v for k, v in args.items() if k.lower() not in FORBIDDEN_ARGS}
        # Rev3: strict allowlist + types; unknown keys rejected, not forwarded.
        spec = TOOL_ARGS[name]
        for k, v in args.items():
            if k not in spec: return 422, {"error": "unexpected_argument", "field": k}
            if v is not None and (not isinstance(v, spec[k])
                                  or (spec[k] is int and isinstance(v, bool))):
                return 422, {"error": "invalid_argument_type", "field": k}
        method, path, timeout, required = TOOLS[name]
        if any(not args.get(k) for k in required): return 422, {"error": "missing_required"}
        for k in ("task_id", "artifact_id"):
            if k in args and not (isinstance(args[k], str) and ID_RE.match(args[k])):
                return 422, {"error": "invalid_id"}
        mapping = self.subject_map.get(principal)
        if not mapping: return 403, {"error": "unknown_subject"}
        if not self._rate_ok(principal): return 429, {"error": "rate_limited"}
        url = self.hub_base + path.format(**{k: quote(args[k], safe="") for k in ("task_id", "artifact_id") if k in args})
        params = {k: args[k] for k in ("limit", "cursor") if k in args}
        body = {k: v for k, v in args.items() if k not in ("task_id", "artifact_id", "limit", "cursor")}
        # Hub identity selected ONLY by OAuth subject mapping; correlation id ours.
        headers = {"Authorization": f"Bearer {mapping['hub_token']}",
                   "X-Correlation-Id": str(uuid.uuid4())}
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=timeout,
                                         follow_redirects=False) as cli:
                r = await cli.request(method, url, params=params, json=body or None, headers=headers)
        except httpx.TimeoutException:
            return 504, {"error": "gateway_timeout", "hint": "amos_get_task"}
        except httpx.HTTPError:
            return 502, {"error": "upstream_error"}
        if len(r.content) > MAX_DOWNLOAD: return 502, {"error": "upstream_too_large"}
        if r.headers.get("content-type", "").startswith("application/json"):
            try: return r.status_code, r.json()
            except ValueError: return 502, {"error": "upstream_bad_json"}
        return r.status_code, {"content_base64": base64.b64encode(r.content).decode(),
                                "sha256": hashlib.sha256(r.content).hexdigest()}

    def _authenticate_client(self, req, form_client_id):
        """Lane G Rev2: resolve the calling client identity for /token and
        /revoke. Returns (client_id, error_response).
        - HTTP Basic (client_secret_basic): verified against the registry's
          sha256 secret hash (constant-time); identity comes ONLY from the
          verified credentials. A form client_id that disagrees is rejected.
        - No Basic: form client_id identifies a PUBLIC client only. A
          confidential client without credentials is 401, never trusted
          on its (forgeable) form field. Unknown form ids pass through as
          public identifiers so revoke stays a no-leak no-op."""
        auth = req.headers.get("authorization", "")
        if auth[:6].lower() == "basic ":
            try:
                raw = base64.b64decode(auth[6:], validate=True).decode()
                cid, _, secret = raw.partition(":")
                cid, secret = unquote_plus(cid), unquote_plus(secret)
            except Exception:
                cid, secret = "", ""
            cfg = self.clients.get(cid)
            ok = bool(cfg and cfg.get("type") == "confidential" and secret
                      and secrets.compare_digest(_h(secret), cfg["client_secret_hash"]))
            if not ok:
                return None, JSONResponse({"error": "invalid_client"}, 401,
                    headers={"WWW-Authenticate": 'Basic realm="amos-gateway"'})
            if form_client_id and form_client_id != cid:
                return None, JSONResponse({"error": "invalid_client"}, 400)
            return cid, None
        if not form_client_id:
            return None, JSONResponse({"error": "invalid_client"}, 400)
        cfg = self.clients.get(form_client_id)
        if cfg and cfg.get("type") == "confidential":
            return None, JSONResponse({"error": "invalid_client"}, 401,
                headers={"WWW-Authenticate": 'Basic realm="amos-gateway"'})
        return form_client_id, None

    def _authorize_params(self, q):
        client = self.clients.get(q.get("client_id", ""))
        if not client: return "invalid_client"
        if q.get("redirect_uri") not in client.get("redirect_uris", []): return "invalid_redirect_uri"
        if q.get("response_type") != "code": return "unsupported_response_type"
        if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"): return "invalid_request"
        if q.get("resource", self.resource) != self.resource: return "invalid_target"
        scope = q.get("scope", SCOPES)
        if not set(scope.split()) <= set(SCOPES.split()): return "invalid_scope"
        return None

    # ---- Lane F: Streamable HTTP helpers ----
    def _origin_ok(self, req):
        origin = req.headers.get("origin")
        if not origin: return True  # non-browser client
        if self.allowed_origins is not None: return origin in self.allowed_origins
        return bool(re.match(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$", origin))

    def _auth(self, req):
        auth = req.headers.get("authorization", "")
        tok = auth[7:] if auth.startswith("Bearer ") else ""
        if tok.startswith("amos_admin_"):
            return None, JSONResponse({"error": "admin_token_rejected"}, 403)
        ident = self.validate(tok)
        if not ident:
            return None, JSONResponse({"error": "invalid_token"}, 401,
                headers={"WWW-Authenticate": f'Bearer resource_metadata="{self.issuer}/.well-known/oauth-protected-resource"'})
        ident["_tok"] = tok
        return ident, None

    def _session(self, req, ident, create=False):
        """Returns (sid, session, error_response).

        Rev2 F-1: after initialize, every POST/GET/DELETE must carry the
        assigned Mcp-Session-Id and the negotiated MCP-Protocol-Version.
        Missing session id / missing or mismatched version -> 400;
        unknown or foreign session id -> 404 (re-initialize). Legacy
        stateless calls are allowed only when the operator explicitly
        constructed Gateway(stateless_compat=True)."""
        sid = req.headers.get("mcp-session-id")
        if create:
            sid = uuid.uuid4().hex
            if self._shared_sessions:
                self._shared_sessions.create(sid, ident["principal"],
                                             DEFAULT_PROTOCOL)
            self.sessions[sid] = {"principal": ident["principal"],
                                  "protocol": DEFAULT_PROTOCOL, "seq": 0,
                                  "events": deque(maxlen=100),
                                  "subscribers": set(), "_sid": sid}
            return sid, self.sessions[sid], None
        if sid is None:
            if self.stateless_compat: return None, None, None
            return None, None, JSONResponse({"error": "missing_session_id"}, 400)
        if self._shared_sessions:
            # Authoritative session may live on another replica.
            row = self._shared_sessions.get(sid)
            if row is None:
                sess = None
            else:
                local = self.sessions.setdefault(
                    sid, {"subscribers": set(), "_sid": sid})
                sess = {**row, "events": deque(row["events"], maxlen=100),
                        "subscribers": local["subscribers"], "_sid": sid}
        else:
            sess = self.sessions.get(sid)
        if not sess or sess["principal"] != ident["principal"]:
            return None, None, JSONResponse({"error": "session_not_found"}, 404)
        proto = req.headers.get("mcp-protocol-version")
        if proto is None:
            return None, None, JSONResponse(
                {"error": "missing_protocol_version"}, 400)
        if proto not in SUPPORTED_PROTOCOLS:
            return None, None, JSONResponse(
                {"error": "unsupported_protocol_version",
                 "supported": list(SUPPORTED_PROTOCOLS)}, 400)
        if proto != sess["protocol"]:
            return None, None, JSONResponse(
                {"error": "protocol_version_mismatch",
                 "negotiated": sess["protocol"]}, 400)
        return sid, sess, None

    def _emit(self, sess, payload):
        """Append a session event and fan out to live GET subscribers.

        Rev2 F-2: subscriber queues are bounded (100); a slow consumer
        drops its oldest queued event instead of growing memory.
        Shared mode: seq is allocated atomically in PG and the event
        is persisted before fan-out, so other replicas replay/poll it."""
        if self._shared_sessions:
            seq = self._shared_sessions.emit(sess["_sid"], payload)
            sess["seq"] = seq
        else:
            sess["seq"] += 1; seq = sess["seq"]
        sess["events"].append((seq, payload))
        for loop, q in list(sess["subscribers"]):
            # notify() may run on a non-event-loop thread (sync worker)
            try: loop.call_soon_threadsafe(self._deliver, q, (seq, payload))
            except RuntimeError: sess["subscribers"].discard((loop, q))
        return seq

    @staticmethod
    def _deliver(q, item):
        if q.full():  # bounded: slow consumer drops oldest
            try: q.get_nowait()
            except asyncio.QueueEmpty: pass
        try: q.put_nowait(item)
        except asyncio.QueueFull: pass

    def notify(self, sid, payload):
        """Server-initiated session event (delivered live to an open GET
        stream and buffered for Last-Event-ID replay). No Hub event
        source is wired to this yet."""
        if self._shared_sessions:
            row = self._shared_sessions.get(sid)
            if row is None: raise KeyError(sid)
            local = self.sessions.setdefault(
                sid, {"subscribers": set(), "_sid": sid})
            sess = {**row, "events": deque(row["events"], maxlen=100),
                    "subscribers": local["subscribers"], "_sid": sid}
            return self._emit(sess, payload)
        sess = self.sessions.get(sid)
        if sess is None: raise KeyError(sid)
        return self._emit(sess, payload)

    def _sse(self, sess, payload, sid=None):
        # Rev2 F-3: session id header on SSE responses too, so an
        # SSE-only initialize client can continue its session.
        seq = self._emit(sess, payload) if sess is not None else 0
        body = f"id: {seq}\nevent: message\ndata: {json.dumps(payload)}\n\n"
        headers = {"Cache-Control": "no-cache"}
        if sid: headers["Mcp-Session-Id"] = sid
        return StreamingResponse(iter([body]), media_type="text/event-stream",
                                 headers=headers)

    def _routes(self):
        app = self.app
        @app.get("/.well-known/oauth-protected-resource")
        async def prm(): return {"resource": self.resource, "authorization_servers": [self.issuer],
                                  "scopes_supported": SCOPES.split(), "bearer_methods_supported": ["header"]}
        @app.get("/.well-known/oauth-authorization-server")
        async def asm(): return {"issuer": self.issuer, "authorization_endpoint": self.issuer + "/authorize",
            "token_endpoint": self.issuer + "/token", "revocation_endpoint": self.issuer + "/revoke",
            "code_challenge_methods_supported": ["S256"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "response_types_supported": ["code"], "scopes_supported": SCOPES.split(),
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "none"],
            "revocation_endpoint_auth_methods_supported": ["client_secret_basic", "none"]}

        @app.get("/authorize")
        async def authorize(req: Request):
            # Rev2: IP limit before validation; per-client key only
            # after client_id is proven registered (params valid).
            limited = self._oauth_limited("authorize", req)
            if limited: return limited
            q = dict(req.query_params)
            err = self._authorize_params(q)
            if err: return JSONResponse({"error": err}, 400)
            limited = self._oauth_limited("authorize-client", req, q["client_id"])
            if limited: return limited
            subject = self.subject_provider(req) if self.subject_provider else None
            if not subject or subject not in self.subject_map:
                return JSONResponse({"error": "login_required"}, 503)  # fail-closed, no header trust
            nonce = secrets.token_urlsafe(32)
            self.store.put_consent(nonce, q, subject, time.time() + 600)
            scope = q.get("scope", SCOPES)
            page = ("<!doctype html><title>AMOS Gateway consent</title>"
                    f"<h1>Authorize {html.escape(q['client_id'])}</h1>"
                    f"<p>Subject: {html.escape(subject)}</p><p>Scopes: {html.escape(scope)}</p>"
                    '<form method="post" action="/authorize/consent">'
                    f'<input type="hidden" name="consent_nonce" value="{nonce}">'
                    '<button name="decision" value="approve">Approve</button>'
                    '<button name="decision" value="deny">Deny</button></form>')
            return HTMLResponse(page)

        @app.post("/authorize/consent")
        async def consent(req: Request):
            limited = self._oauth_limited("consent", req)
            if limited: return limited
            f = await self._read_form(req)
            if f is None: return JSONResponse({"error": "body_too_large"}, 413)
            row = self.store.pop_consent(f.get("consent_nonce", ""))  # single-use
            if not row or row["exp"] < time.time():
                return JSONResponse({"error": "invalid_consent"}, 400)
            # Consent is bound to the subject authenticated at /authorize;
            # a different session cannot redeem it.
            subject = self.subject_provider(req) if self.subject_provider else None
            if subject != row["subject"]:
                return JSONResponse({"error": "consent_subject_mismatch"}, 403)
            q = json.loads(row["params"])
            if self._authorize_params(q): return JSONResponse({"error": "invalid_request"}, 400)
            sep = "&" if "?" in q["redirect_uri"] else "?"
            if f.get("decision") != "approve":
                return RedirectResponse(q["redirect_uri"] + sep + urlencode(
                    {"error": "access_denied", "state": q.get("state", "")}), 302)
            code = self.issue_code(q["client_id"], q["redirect_uri"], q["code_challenge"],
                                   q.get("resource", self.resource), row["subject"],
                                   q.get("scope", SCOPES))
            return RedirectResponse(q["redirect_uri"] + sep + urlencode(
                {"code": code, "state": q.get("state", "")}), 302)

        @app.post("/token")
        async def token(req: Request):
            limited = self._oauth_limited("token", req)
            if limited: return limited
            f = await self._read_form(req)
            if f is None: return JSONResponse({"error": "body_too_large"}, 413)
            cid, err = self._authenticate_client(req, f.get("client_id"))
            if err: return err
            limited = self._oauth_limited("token-client", req, cid)
            if limited: return limited
            try:
                if f.get("grant_type") == "refresh_token":
                    return self.refresh(f.get("refresh_token", ""), cid)
                return self.exchange(f.get("code", ""), f.get("code_verifier", ""),
                                     f.get("redirect_uri", ""), f.get("resource", ""), cid)
            except ValueError as e: return JSONResponse({"error": str(e)}, 400)
        @app.post("/revoke")
        async def revoke(req: Request):
            limited = self._oauth_limited("revoke", req)
            if limited: return limited
            f = await self._read_form(req)
            if f is None: return JSONResponse({"error": "body_too_large"}, 413)
            # Lane G Rev2: confidential identity only from verified Basic
            # credentials; public identity from form client_id. Store still
            # atomically binds token-row client_id (no-leak no-op on mismatch).
            cid, err = self._authenticate_client(req, f.get("client_id"))
            if err: return err
            limited = self._oauth_limited("revoke-client", req, cid)
            if limited: return limited
            self.revoke(f.get("token", ""), cid); return {}
        @app.post("/mcp")
        async def mcp(req: Request):
            if not self._origin_ok(req):
                return JSONResponse({"error": "origin_forbidden"}, 403)
            ident, err = self._auth(req)
            if err: return err
            accept = req.headers.get("accept", "")
            if accept and "application/json" not in accept and "text/event-stream" not in accept and "*/*" not in accept:
                return JSONResponse({"error": "not_acceptable"}, 406)
            proto = req.headers.get("mcp-protocol-version")
            if proto and proto not in SUPPORTED_PROTOCOLS:
                return JSONResponse({"error": "unsupported_protocol_version",
                                     "supported": list(SUPPORTED_PROTOCOLS)}, 400)
            raw = await self._read_limited(req, MAX_BODY)
            if raw is None: return JSONResponse({"error": "body_too_large"}, 413)
            try: msg = json.loads(raw)
            except ValueError: return {"jsonrpc": "2.0", "id": None,
                                       "error": {"code": -32700, "message": "parse_error"}}
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid_request"}}
            method, mid = msg.get("method"), msg.get("id")
            # Audit fix 3 + Rev2 GA-R3-1: body read may be slow; revalidate
            # BEFORE session creation/dispatch so revocation/expiry during
            # upload takes effect and leaves no orphan session.
            fresh = self.validate(ident.get("_tok", ""))
            if not fresh or fresh["principal"] != ident["principal"]:
                return JSONResponse({"error": "invalid_token"}, 401)
            ident = {**fresh, "_tok": ident["_tok"]}
            sid, sess, serr = self._session(req, ident, create=(method == "initialize"))
            if serr: return serr
            want_sse = "text/event-stream" in accept and "application/json" not in accept
            def respond(payload):
                if want_sse: return self._sse(sess, payload, sid)
                r = JSONResponse(payload)
                if sid: r.headers["Mcp-Session-Id"] = sid
                return r
            def result(r): return respond({"jsonrpc": "2.0", "id": mid, "result": r})
            if method == "initialize":
                want = (msg.get("params") or {}).get("protocolVersion")
                ver = want if want in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
                if sess is not None:
                    sess["protocol"] = ver
                    if self._shared_sessions:
                        self._shared_sessions.set_protocol(sid, ver)
                return result({"protocolVersion": ver,
                               "capabilities": {"tools": {"listChanged": False}},
                               "serverInfo": {"name": "amos-gateway", "version": "0.4.0"},
                               "instructions": SERVER_INSTRUCTIONS})
            if isinstance(method, str) and method.startswith("notifications/"):
                return Response(status_code=202)  # no body per spec
            if method == "ping": return result({})
            if method == "tools/list":
                return result({"tools": [{"name": n,
                    "description": TOOL_META[n][0],
                    "annotations": TOOL_META[n][1],
                    "inputSchema": {"type": "object", "required": req_,
                      "additionalProperties": False,
                      "properties": {k: {"type": {str: "string", int: "integer",
                        list: "array", dict: "object"}[t]}
                        for k, t in TOOL_ARGS[n].items()}}}
                    for n, (_, _, _, req_) in TOOLS.items()]})
            if method == "tools/call":
                p = msg.get("params") or {}
                status, payload = await self.call_tool(p.get("name", ""), p.get("arguments") or {},
                                                       ident["principal"], ident["scope"])
                return result({"isError": status >= 400, "status": status,
                               "content": [{"type": "text", "text": json.dumps(payload)}],
                               "structuredContent": payload})
            return respond({"jsonrpc": "2.0", "id": mid,
                            "error": {"code": -32601, "message": "method_not_found"}})

        @app.get("/mcp")
        async def mcp_stream(req: Request):
            """Server->client SSE stream (Streamable HTTP). Priming event
            first; Last-Event-ID replays buffered session events, then
            events emitted after the stream opens are delivered live
            (Rev2 F-2) with heartbeat comments between them."""
            if not self._origin_ok(req):
                return JSONResponse({"error": "origin_forbidden"}, 403)
            ident, err = self._auth(req)
            if err: return err
            if "text/event-stream" not in req.headers.get("accept", ""):
                return JSONResponse({"error": "not_acceptable"}, 406)
            sid, sess, serr = self._session(req, ident)
            if serr: return serr
            if sess is None:  # stateless_compat: no session to stream
                return JSONResponse({"error": "missing_session_id"}, 400)
            queue = asyncio.Queue(maxsize=100)
            sub = (asyncio.get_running_loop(), queue)
            sess["subscribers"].add(sub)  # register before snapshot: no gap
            last = req.headers.get("last-event-id")
            last_sent = int(last) if last and last.isdigit() else sess["seq"]
            replay = [(i, pl) for i, pl in sess["events"] if i > last_sent] \
                if last and last.isdigit() else []
            if replay: last_sent = max(last_sent, replay[-1][0])
            async def gen():
                try:
                    yield "retry: 3000\n\n"
                    for i, pl in replay:
                        yield f"id: {i}\nevent: message\ndata: {json.dumps(pl)}\n\n"
                    sent = last_sent
                    idle = 0.0
                    while True:
                        # Shared mode polls the PG event table so events
                        # emitted on another replica reach this stream;
                        # local queue still delivers same-replica events
                        # immediately (dedup by seq).
                        wait = 0.25 if self._shared_sessions \
                            else self.heartbeat_seconds
                        try:
                            item = await asyncio.wait_for(queue.get(), wait)
                        except asyncio.TimeoutError:
                            if self._shared_sessions:
                                rows = await asyncio.to_thread(
                                    self._shared_sessions.events_after,
                                    sid, sent)
                                if rows is None: break  # deleted anywhere
                                for i, pl in rows:
                                    sent = i
                                    yield (f"id: {i}\nevent: message\n"
                                           f"data: {json.dumps(pl)}\n\n")
                                if rows: idle = 0.0; continue
                            idle += wait
                            if idle >= self.heartbeat_seconds:
                                idle = 0.0
                                yield ": heartbeat\n\n"
                            continue
                        if item is None: break  # session terminated
                        i, pl = item
                        if i <= sent: continue  # already replayed
                        sent = i; idle = 0.0
                        yield f"id: {i}\nevent: message\ndata: {json.dumps(pl)}\n\n"
                finally:
                    sess["subscribers"].discard(sub)
            headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                       "Mcp-Session-Id": sid}
            return StreamingResponse(gen(), media_type="text/event-stream", headers=headers)

        @app.delete("/mcp")
        async def mcp_delete(req: Request):
            if not self._origin_ok(req):
                return JSONResponse({"error": "origin_forbidden"}, 403)
            ident, err = self._auth(req)
            if err: return err
            sid, sess, serr = self._session(req, ident)
            if serr: return serr
            if sess is None:
                return JSONResponse({"error": "missing_session_id"}, 400)
            for loop, q in list(sess["subscribers"]):  # close live streams
                try: loop.call_soon_threadsafe(self._deliver, q, None)
                except RuntimeError: pass
            if self._shared_sessions:
                self._shared_sessions.delete(sid)
            self.sessions.pop(sid, None)
            return Response(status_code=204)

    _held_locks = {}  # abspath -> (fd, owner_pid), held for process lifetime

    def _acquire_singleton_lock(self, lock_path):
        path = lock_path or os.environ.get("AMOS_GATEWAY_LOCK_PATH") or os.path.join(
            tempfile.gettempdir(), "amos-gateway-singleton.lock")
        if path == "off":
            # GA-R3-1 (audit Rev4): no opt-out. A deployment env typo
            # must not silently disable process isolation.
            raise ValueError(
                "AMOS_GATEWAY_LOCK_PATH=off is not supported: "
                "singleton lock cannot be disabled")
        path = os.path.abspath(path)
        held = Gateway._held_locks.get(path)
        if held is not None:
            fd, owner_pid = held
            if owner_pid != os.getpid():
                # Inherited via fork (pre-fork server): the flock fd
                # is shared with the parent, so this child has NOT
                # independently acquired exclusivity. Fail closed.
                # Do NOT close the inherited fd: closing any duplicate
                # would release the parent's flock.
                raise ValueError(
                    "gateway lock inherited via fork from pid "
                    f"{owner_pid} (this pid {os.getpid()}): refusing "
                    "pre-fork multi-worker startup")
            self.lock_path = path
            self._lock_owner_pid = owner_pid
            return
        # Startup grace: register this pid, wait briefly, and refuse
        # if a sibling process registered too — so a simultaneous
        # multi-worker spawn (uvicorn --workers N) fails ALL workers,
        # not just the lock losers. A late sibling is refused by the
        # flock below. Dead pids are pruned.
        grace = float(os.environ.get("AMOS_GATEWAY_STARTUP_GRACE", "1.5"))
        if grace > 0:
            peers = path + ".peers"
            pfd = os.open(peers, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(pfd, fcntl.LOCK_EX)
                raw = os.read(pfd, 65536).decode(errors="ignore")
                live = []
                for tok in raw.split():
                    try:
                        pid = int(tok); os.kill(pid, 0); live.append(pid)
                    except (ValueError, OSError):
                        pass
                if os.getpid() not in live:
                    live.append(os.getpid())
                os.ftruncate(pfd, 0); os.lseek(pfd, 0, 0)
                os.write(pfd, " ".join(map(str, live)).encode())
            finally:
                os.close(pfd)
            time.sleep(grace)
            pfd = os.open(peers, os.O_RDWR)
            try:
                fcntl.flock(pfd, fcntl.LOCK_EX)
                raw = os.read(pfd, 65536).decode(errors="ignore")
                live = []
                for tok in raw.split():
                    try:
                        pid = int(tok); os.kill(pid, 0); live.append(pid)
                    except (ValueError, OSError):
                        pass
                if len(live) > 1:
                    raise ValueError(
                        "gateway multi-process startup detected "
                        f"(pids {live}): refusing multi-worker startup")
            finally:
                os.close(pfd)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise ValueError(
                "gateway single-process lock already held by another "
                f"process ({path}): refusing multi-worker startup")
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
        Gateway._held_locks[path] = (fd, os.getpid())
        self.lock_path = path
        self._lock_owner_pid = os.getpid()


def create_app(**kw): return Gateway(**kw).app
