"""P0-C2 Artifact upload/download (scheme Rev5, implementation Rev2).

Auth-before-body ASGI middleware for upload; deadlines (contract
addendum, C2-I1): upload body receive 120s + idle 15s, processing
10s covering magic check, row-lock wait, storage write, metadata and
audit commit, total request 150s; download verify spool inside the
10s processing budget, byte sending 120s, total 150s. Timeout /
disconnect cleans spools and never leaves half-visible metadata
(commit-then-timeout retries with the same idempotency key -> 200).
Content validation is streaming/bounded-memory for every MIME (C2-I2).
"""
import asyncio, codecs, hashlib, json, os, re, tempfile, threading, time, uuid
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from starlette.responses import Response
from .db import get_db, SessionLocal
from .models import Artifact, Task
from .principal_auth import authenticate, require_principal
from .audit_outbox import enqueue, AuditUnavailable
from .lease import validate_lease, deny, aware
from .artifacts import _default_storage
from .storage import StorageDeadlineExceeded

router = APIRouter()
MAX_BYTES = 50 * 1024 * 1024
# Frozen contract values (addendum); env overrides exist so tests can
# shorten deadlines, production defaults are the contract numbers.
RECEIVE_DEADLINE = 120.0
IDLE_TIMEOUT = 15.0
TOTAL_DEADLINE = 150.0
PROCESS_BUDGET = 10.0
SEND_DEADLINE = 120.0
SPOOL_TOTAL_MAX = int(os.environ.get("ARTIFACT_SPOOL_TOTAL_MAX", str(512 * 1024 * 1024)))
UPLOAD_RE = re.compile(r"^/muse/v1/tasks/([^/]+)/artifacts$")
DOWNLOAD_RE = re.compile(r"^/chatgpt/v1/artifacts/([^/]+)/download$")
ALLOWED_FIELDS = {"file", "lease_id", "fencing_token", "idempotency_key", "content_type"}

def _deadline(env, default):
    try:
        return float(os.environ.get(env, default))
    except ValueError:
        return float(default)
def receive_deadline(): return _deadline("ARTIFACT_RECEIVE_DEADLINE_S", RECEIVE_DEADLINE)
def idle_timeout(): return _deadline("ARTIFACT_IDLE_TIMEOUT_S", IDLE_TIMEOUT)
def total_deadline(): return _deadline("ARTIFACT_TOTAL_DEADLINE_S", TOTAL_DEADLINE)
def process_budget(): return _deadline("ARTIFACT_PROCESS_BUDGET_S", PROCESS_BUDGET)
def send_deadline(): return _deadline("ARTIFACT_SEND_DEADLINE_S", SEND_DEADLINE)

_storage_override = None
def get_storage():
    return _storage_override if _storage_override is not None else _default_storage()
def set_storage_override(s):
    global _storage_override; _storage_override = s

def spool_dir():
    d = os.environ.get("ARTIFACT_SPOOL_DIR") or os.path.join(tempfile.gettempdir(), "amos-spool")
    os.makedirs(d, exist_ok=True); return d

def _spool_total():
    d = spool_dir(); total = 0
    for n in os.listdir(d):
        try: total += os.path.getsize(os.path.join(d, n))
        except OSError: pass
    return total

_slots_lock = threading.Lock()
_slots = {"global": 0, "per": {}}
GLOBAL_SLOTS = int(os.environ.get("ARTIFACT_UPLOAD_GLOBAL_SLOTS", "4"))
PER_PRINCIPAL_SLOTS = int(os.environ.get("ARTIFACT_UPLOAD_PER_PRINCIPAL_SLOTS", "2"))
def _acquire_slot(pid):
    with _slots_lock:
        if _slots["global"] >= GLOBAL_SLOTS or _slots["per"].get(pid, 0) >= PER_PRINCIPAL_SLOTS:
            return False
        _slots["global"] += 1; _slots["per"][pid] = _slots["per"].get(pid, 0) + 1
        return True
def _release_slot(pid):
    with _slots_lock:
        _slots["global"] = max(0, _slots["global"] - 1)
        _slots["per"][pid] = max(0, _slots["per"].get(pid, 0) - 1)

def _err_body(code): return {"detail": {"code": code}}

async def _send_json(send, status, code, headers=None):
    body = json.dumps(_err_body(code)).encode()
    hdrs = [(b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode())]
    for k, v in (headers or {}).items():
        hdrs.append((k.lower().encode(), str(v).encode()))
    await send({"type": "http.response.start", "status": status, "headers": hdrs})
    await send({"type": "http.response.body", "body": body})

class _TotalDeadlineExceeded(Exception):
    pass

class UploadAuthMiddleware:
    """Pure ASGI: upload auth+scope+rate+CL precheck BEFORE body read;
    receive/idle/total deadlines on upload, total deadline on download."""
    def __init__(self, app):
        self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if scope.get("method") == "GET" and DOWNLOAD_RE.match(path):
            return await self._download(scope, receive, send)
        if scope.get("method") != "POST" or not UPLOAD_RE.match(path):
            return await self.app(scope, receive, send)
        req_start = time.monotonic()
        scope["amos_request_start"] = req_start
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        authorization = headers.get("authorization")
        db = SessionLocal()
        try:
            try:
                ctx = authenticate(db, authorization)
            except HTTPException as e:
                code = (e.detail or {}).get("code", "unauthorized")
                if not self._audit_denied(db, authorization, code, None):
                    return await _send_json(send, 503, "audit_unavailable")
                return await _send_json(send, e.status_code, code)
            if ctx.principal_type != "muse" or "artifacts:write" not in ctx.scopes:
                if not self._audit_denied(db, authorization, "forbidden", ctx):
                    return await _send_json(send, 503, "audit_unavailable")
                return await _send_json(send, 403, "forbidden")
            from .rate_limit import check_claim_rate
            try:
                os.environ.setdefault("CLAIM_RATE_LIMIT_PER_MIN", "120")
                check_claim_rate(db, ctx.principal_id)
            except HTTPException as e:
                return await _send_json(send, 429, "rate_limited",
                                        {"Retry-After": e.headers.get("Retry-After", "60") if e.headers else "60"})
            cl = headers.get("content-length")
            if cl and cl.isdigit() and int(cl) > MAX_BYTES + 1024 * 1024:
                if not self._audit_denied(db, authorization, "payload_too_large", ctx):
                    return await _send_json(send, 503, "audit_unavailable")
                return await _send_json(send, 413, "payload_too_large")
            if _spool_total() > SPOOL_TOTAL_MAX:
                return await _send_json(send, 503, "spool_capacity")
            if not _acquire_slot(ctx.principal_id):
                return await _send_json(send, 503, "upload_concurrency")
        except OperationalError:
            # FRR-R1-1 Rev3: this middleware runs OUTSIDE FastAPI's
            # exception-handler layer, so a DB lock error in
            # authenticate()/rate check would escape as a bare 500.
            # Map to the same retryable 503 contract as the API layer.
            db.rollback()
            return await _send_json(send, 503, "database_unavailable")
        finally:
            db.close()
        scope["amos_principal"] = ctx
        recv_dl, idle_dl, total_dl = receive_deadline(), idle_timeout(), total_deadline()
        state = {"bytes": 0, "last": req_start, "over": False, "started": False}
        async def wrapped_receive():
            now = time.monotonic()
            remaining = min(recv_dl - (now - req_start),
                            idle_dl - (now - state["last"]),
                            total_dl - (now - req_start))
            if remaining <= 0:
                raise TimeoutError("receive_deadline")
            msg = await asyncio.wait_for(receive(), timeout=remaining)
            if msg["type"] == "http.request":
                state["bytes"] += len(msg.get("body", b""))
                state["last"] = time.monotonic()
                if state["bytes"] > MAX_BYTES + 1024 * 1024:
                    state["over"] = True
                    raise OverflowError("payload_too_large")
            elif msg["type"] == "http.disconnect":
                raise ConnectionError("client_disconnect")
            return msg
        async def wrapped_send(msg):
            if msg["type"] == "http.response.start":
                state["started"] = True
            await send(msg)
        scope["amos_receive_state"] = state
        try:
            remaining_total = total_dl - (time.monotonic() - req_start)
            if remaining_total <= 0:
                raise TimeoutError("total_deadline")
            await asyncio.wait_for(self.app(scope, wrapped_receive, wrapped_send),
                                   timeout=remaining_total)
        except OverflowError:
            if not state["started"]:
                await _send_json(send, 413, "payload_too_large")
        except (TimeoutError, asyncio.TimeoutError):
            if not state["started"]:
                try:
                    await _send_json(send, 408, "request_timeout")
                except Exception:
                    pass
        except ConnectionError:
            pass  # client gone; endpoint finally-blocks clean spool
        finally:
            _release_slot(ctx.principal_id)

    async def _download(self, scope, receive, send):
        """C2-I1: download byte-send deadline (120s) + total (150s).

        Every ASGI send is bounded by the remaining send/total budget; a
        stalled client raises TimeoutError into the response object, whose
        background/finally cleanup deletes the verify spool. Client
        disconnect propagates the same way.
        """
        req_start = time.monotonic()
        scope["amos_request_start"] = req_start
        total_dl, send_dl = total_deadline(), send_deadline()
        state = {"send_start": None}
        async def wrapped_send(msg):
            now = time.monotonic()
            if msg["type"] == "http.response.start" and state["send_start"] is None:
                state["send_start"] = now
            remaining = total_dl - (now - req_start)
            if state["send_start"] is not None:
                remaining = min(remaining, send_dl - (now - state["send_start"]))
            if remaining <= 0:
                raise TimeoutError("download_send_deadline")
            await asyncio.wait_for(send(msg), timeout=remaining)
        try:
            await asyncio.wait_for(self.app(scope, receive, wrapped_send),
                                   timeout=max(total_dl, 0.001))
        except (TimeoutError, asyncio.TimeoutError, ConnectionError):
            pass  # connection aborted; spool cleanup in response finally

    @staticmethod
    def _audit_denied(db, authorization, code, ctx):
        class Anon:
            principal_id = ctx.principal_id if ctx else None
            principal_type = ctx.principal_type if ctx else "anonymous"
            correlation_id = ctx.correlation_id if ctx else uuid.uuid4().hex
        try:
            enqueue(db, Anon(), "artifact.upload", "task", None, "denied", code)
            db.commit(); return True
        except Exception:
            db.rollback(); return False

# --- filename / content checks ---
def sanitize_filename(name):
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ord(ch) >= 32 and ord(ch) != 127).strip()
    if not name: name = "file"
    while len(name.encode()) > 300:
        name = name[:-1]
    return name or "file"

def content_disposition(filename):
    ascii_fb = "".join(ch if (ch.isascii() and (ch.isalnum() or ch in "._-")) else "_"
                       for ch in filename) or "file"
    star = quote(filename, safe="!#$&+-.^_`|~")
    return f'attachment; filename="{ascii_fb}"; filename*=UTF-8\'\'{star}'

BINARY_MAGICS = [b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"%PDF-", b"PK\x03\x04",
                 b"PK\x05\x06", b"\x7fELF", b"MZ"]

def _validate_text_stream(spool_path, chunk_size=262144):
    dec = codecs.getincrementaldecoder("utf-8")("strict")
    with open(spool_path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            if b"\x00" in chunk:
                raise ValueError("nul in text")
            dec.decode(chunk)
    dec.decode(b"", final=True)

# --- C2-I2: streaming JSON validator (bounded memory) ---
# Incremental byte-level grammar check: never materialises the document,
# a string, or a number token. Stack depth is capped; chunk size 64KB.
_JSON_MAX_DEPTH = 512
_STR_SPECIAL = re.compile(rb'["\\\x00-\x1f]')

class _JsonStreamValidator:
    def __init__(self):
        self.stack = []          # '{' or '['
        self.state = "value"     # value|key|colon|comma_or_end|done
        self.in_string = False
        self.string_is_key = False
        self.escape = False
        self.unicode_left = 0
        self.literal = None      # remaining expected bytes of true/false/null
        self.number_state = None
        self.decoder = codecs.getincrementaldecoder("utf-8")("strict")

    def _bad(self):
        raise ValueError("invalid json")

    def _value_done(self):
        self.state = "comma_or_end" if self.stack else "done"

    def feed(self, chunk: bytes):
        self.decoder.decode(chunk)  # UTF-8 validity, output discarded (bounded)
        i, n = 0, len(chunk)
        while i < n:
            if self.in_string:
                if self.unicode_left:
                    c = chunk[i:i+1]
                    if c not in b"0123456789abcdefABCDEF":
                        self._bad()
                    self.unicode_left -= 1; i += 1; continue
                if self.escape:
                    c = chunk[i:i+1]; i += 1; self.escape = False
                    if c == b"u":
                        self.unicode_left = 4
                    elif c not in b'"\\/bfnrt':
                        self._bad()
                    continue
                m = _STR_SPECIAL.search(chunk, i)
                if m is None:
                    return
                c = chunk[m.start():m.start()+1]; i = m.start() + 1
                if c == b'"':
                    self.in_string = False
                    if self.string_is_key:
                        self.state = "colon"
                    else:
                        self._value_done()
                elif c == b"\\":
                    self.escape = True
                else:
                    self._bad()  # raw control char in string
                continue
            if self.literal is not None:
                take = min(len(self.literal), n - i)
                if chunk[i:i+take] != self.literal[:take]:
                    self._bad()
                self.literal = self.literal[take:]; i += take
                if not self.literal:
                    self.literal = None; self._value_done()
                continue
            if self.number_state is not None:
                i = self._feed_number(chunk, i)
                continue
            c = chunk[i:i+1]; i += 1
            if c in b" \t\n\r":
                continue
            if self.state == "value":
                if c == b"{":
                    self._push("{"); self.state = "key_or_end"
                elif c == b"[":
                    self._push("["); self.state = "value_or_end"
                elif c == b'"':
                    self.in_string = True; self.string_is_key = False
                elif c == b"t":
                    self.literal = b"rue"
                elif c == b"f":
                    self.literal = b"alse"
                elif c == b"n":
                    self.literal = b"ull"
                elif c == b"-" or c.isdigit():
                    self.number_state = "start"
                    i = self._feed_number(chunk, i - 1)
                else:
                    self._bad()
            elif self.state == "value_or_end":
                if c == b"]" and self.stack and self.stack[-1] == "[":
                    self.stack.pop(); self._value_done()
                else:
                    i -= 1; self.state = "value"
            elif self.state == "key_or_end":
                if c == b"}" and self.stack and self.stack[-1] == "{":
                    self.stack.pop(); self._value_done()
                elif c == b'"':
                    self.in_string = True; self.string_is_key = True
                else:
                    self._bad()
            elif self.state == "key":
                if c == b'"':
                    self.in_string = True; self.string_is_key = True
                else:
                    self._bad()
            elif self.state == "colon":
                if c != b":":
                    self._bad()
                self.state = "value"
            elif self.state == "comma_or_end":
                top = self.stack[-1] if self.stack else None
                if c == b"," and top == "{":
                    self.state = "key"
                elif c == b"," and top == "[":
                    self.state = "value"
                elif c == b"}" and top == "{":
                    self.stack.pop(); self._value_done()
                elif c == b"]" and top == "[":
                    self.stack.pop(); self._value_done()
                else:
                    self._bad()
            else:  # done: only whitespace may follow
                self._bad()

    def _push(self, ch):
        if len(self.stack) >= _JSON_MAX_DEPTH:
            self._bad()
        self.stack.append(ch)

    def _feed_number(self, chunk, i):
        # states: start, minus, zero, int, frac_dot, frac, exp, exp_sign, exp_digits
        n = len(chunk)
        while i < n:
            c = chunk[i:i+1]; st = self.number_state
            if st == "start":
                if c == b"-": self.number_state = "minus"
                elif c == b"0": self.number_state = "zero"
                elif c.isdigit(): self.number_state = "int"
                else: self._bad()
            elif st == "minus":
                if c == b"0": self.number_state = "zero"
                elif c.isdigit() and c != b"0": self.number_state = "int"
                else: self._bad()
            elif st == "zero":
                if c == b".": self.number_state = "frac_dot"
                elif c in b"eE": self.number_state = "exp"
                else: break
            elif st == "int":
                if c.isdigit(): pass
                elif c == b".": self.number_state = "frac_dot"
                elif c in b"eE": self.number_state = "exp"
                else: break
            elif st == "frac_dot":
                if c.isdigit(): self.number_state = "frac"
                else: self._bad()
            elif st == "frac":
                if c.isdigit(): pass
                elif c in b"eE": self.number_state = "exp"
                else: break
            elif st == "exp":
                if c in b"+-": self.number_state = "exp_sign"
                elif c.isdigit(): self.number_state = "exp_digits"
                else: self._bad()
            elif st == "exp_sign":
                if c.isdigit(): self.number_state = "exp_digits"
                else: self._bad()
            elif st == "exp_digits":
                if not c.isdigit(): break
            i += 1
        else:
            return i
        # terminator byte not consumed; number must be in a complete state
        if self.number_state not in ("zero", "int", "frac", "exp_digits"):
            self._bad()
        self.number_state = None
        self._value_done()
        return i

    def finish(self):
        self.decoder.decode(b"", final=True)
        if self.number_state is not None:
            if self.number_state not in ("zero", "int", "frac", "exp_digits"):
                self._bad()
            self.number_state = None; self._value_done()
        if self.in_string or self.literal is not None or self.stack \
                or self.state != "done":
            self._bad()

def validate_json_stream(spool_path):
    v = _JsonStreamValidator()
    with open(spool_path, "rb") as f:
        while True:
            chunk = f.read(64 * 1024)
            if not chunk:
                break
            v.feed(chunk)
    v.finish()


def check_content(declared, spool_path, size):
    ct = (declared or "").split(";")[0].strip().lower()
    with open(spool_path, "rb") as f:
        head = f.read(16)
    def bad(): raise HTTPException(415, detail={"code": "unsupported_media_type"})
    if ct == "image/png":
        if not head.startswith(BINARY_MAGICS[0]): bad()
    elif ct == "image/jpeg":
        if not head.startswith(BINARY_MAGICS[1]): bad()
    elif ct == "application/pdf":
        if not head.startswith(b"%PDF-"): bad()
    elif ct == "application/zip":
        if not (head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06")): bad()
    elif ct == "application/json":
        try:
            validate_json_stream(spool_path)
        except Exception: bad()
    elif ct.startswith("text/") and len(ct) > 5:
        if any(head.startswith(m) for m in BINARY_MAGICS): bad()
        try:
            _validate_text_stream(spool_path)
        except Exception: bad()
    else:
        bad()
    return ct

def _art_out(a):
    return {"artifact_id": a.artifact_id, "task_id": a.task_id, "filename": a.filename,
            "content_type": a.media_type, "size_bytes": a.size_bytes, "sha256": a.sha256,
            "created_at": aware(a.created_at).isoformat() if a.created_at else None}

class _ProcessBudgetExceeded(Exception):
    pass

def _check_budget(proc_start):
    if time.monotonic() - proc_start > process_budget():
        raise _ProcessBudgetExceeded()

def _call_storage(fn, *args, deadline=None):
    """Pass absolute deadline when backend accepts it (test fakes may
    not; route thread boundary below still hard-bounds those)."""
    import inspect
    params = inspect.signature(fn).parameters
    if "deadline" in params or any(v.kind == inspect.Parameter.VAR_KEYWORD
                                    for v in params.values()):
        return fn(*args, deadline=deadline)
    return fn(*args)

def _put_bounded(storage, key, spool_path, size, sha, deadline):
    """Hard boundary (C2-I1-R2): storage write runs in a daemon thread
    with the absolute deadline propagated into every storage request;
    route waits at most until deadline + 0.5s cleanup grace (multipart
    abort). If the thread still has not settled, route returns 503 and
    any late-completing object is unreferenced -> reclaim ledger."""
    box = {}
    def run():
        try:
            _call_storage(storage.put_stream, key, spool_path, size, sha,
                          deadline=deadline)
        except BaseException as e:
            box["exc"] = e
    th = threading.Thread(target=run, daemon=True, name="artifact-put")
    th.start()
    th.join(max(0.0, deadline - time.monotonic()) + 0.5)
    if th.is_alive():
        raise _ProcessBudgetExceeded()
    exc = box.get("exc")
    if isinstance(exc, StorageDeadlineExceeded):
        raise _ProcessBudgetExceeded()
    if exc is not None:
        raise exc

def _read_bounded(storage, key, deadline, out, h):
    """Hard boundary for download verify read: producer thread feeds a
    bounded queue; consumer waits only until the absolute deadline.
    Read-only producer, so abandoning it has no side effects."""
    import queue as _queue
    q = _queue.Queue(maxsize=8); abandon = threading.Event()
    def put(item):
        while not abandon.is_set():
            try:
                q.put(item, timeout=0.1); return
            except _queue.Full:
                continue
    def run():
        try:
            for chunk in _call_storage(storage.open_read, key, deadline=deadline):
                put(("chunk", chunk))
                if abandon.is_set(): return
            put(("done", None))
        except BaseException as e:
            put(("exc", e))
    th = threading.Thread(target=run, daemon=True, name="artifact-get")
    th.start(); size = 0
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _ProcessBudgetExceeded()
            try:
                kind, val = q.get(timeout=remaining)
            except _queue.Empty:
                raise _ProcessBudgetExceeded()
            if kind == "done":
                return size
            if kind == "exc":
                if isinstance(val, StorageDeadlineExceeded):
                    raise _ProcessBudgetExceeded()
                raise val
            size += len(val); h.update(val); out.write(val)
            if size > MAX_BYTES:
                raise HTTPException(503, detail={"code": "integrity_check_failed"})
    finally:
        abandon.set()

def _delete_bounded(storage, key):
    """Hard 0.5s bound even if backend ignores deadline (B-R3-1):
    delete runs in daemon thread, caller waits at most 0.5s."""
    def run():
        try:
            _call_storage(storage.delete, key,
                          deadline=time.monotonic() + 0.5)
        except Exception:
            pass  # orphan left for reclaim ledger
    th = threading.Thread(target=run, daemon=True, name="artifact-delete")
    th.start(); th.join(0.5)

def _timeout_detail(proc_start, audit_written, marks):
    """Server-side stage timings (B-R3-1): observable segments from
    proc_start to timeout response, so budget compliance is asserted
    on server processing time, not client total (which includes
    receive/auth/scheduling outside the budget)."""
    now = time.monotonic()
    timing = {"budget_s": round(process_budget(), 3),
              "server_process_s": round(now - proc_start, 3)}
    prev = proc_start
    for name, ts in marks:
        timing[name + "_s"] = round(ts - prev, 3); prev = ts
    timing["cleanup_audit_s"] = round(now - prev, 3)
    return {"code": "process_budget_exceeded",
            "audit_written": audit_written, "timing": timing}

def _is_lock_error(exc):
    """True for transient DB lock contention (SQLite busy/snapshot,
    PG lock_timeout) anywhere in the cause chain. FRR-R1-1: these
    must retry within budget or surface as 503, never bare 500."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        msg = str(exc).lower()
        if "database is locked" in msg or "database table is locked" in msg \
                or "busy" in msg or "lock timeout" in msg \
                or "canceling statement due to lock" in msg:
            return True
        exc = exc.__cause__ or exc.__context__
    return False

def _bound_db_timeouts(db, proc_start):
    """Bound lock/statement waits by the remaining processing budget
    so the metadata+audit commit cannot run past it unbounded.
    Expired budget -> 1ms minimal wait (fail closed, no fresh allowance).
    Must be called BEFORE enqueue(): enqueue flushes, and that flush
    is itself a DB write that can block on a competing lock."""
    remaining_ms = max(int((process_budget() - (time.monotonic() - proc_start)) * 1000), 1)
    if db.bind.dialect.name == "postgresql":
        db.execute(text(f"SET LOCAL lock_timeout = '{min(5000, remaining_ms)}ms'"))
        db.execute(text(f"SET LOCAL statement_timeout = '{remaining_ms}ms'"))
    else:
        db.execute(text(f"PRAGMA busy_timeout = {remaining_ms}"))
    return remaining_ms

def _reset_db_timeouts(db):
    """SQLite busy_timeout is per-connection and survives pool return;
    restore the sqlite3 default so a bounded request does not poison
    the pooled connection for the next one. PG SET LOCAL expires with
    the transaction, nothing to reset."""
    if db.bind.dialect.name == "postgresql":
        return
    # Capture the pooled connection record up front: if both reset
    # attempts fail, rollback may already have returned the poisoned
    # connection to the pool, where Session/Connection.invalidate()
    # is a no-op; the record can still be invalidated (C2-I1-R5).
    record = None
    try:
        record = db.connection().connection._connection_record
    except Exception:
        pass
    try:
        db.execute(text("PRAGMA busy_timeout = 5000"))
    except Exception:
        # session may be in pending-rollback state (e.g. deny/audit
        # commit hit the bound under lock): roll back and retry, else
        # the poisoned timeout would survive pool return (C2-I1-R4).
        # Call sites are request-end / post-commit only.
        try:
            db.rollback()
            db.execute(text("PRAGMA busy_timeout = 5000"))
        except Exception:
            # C2-I1-R5: reset failure must not be swallowed as success.
            # Discard the connection so it cannot re-enter the pool
            # carrying this request's low busy_timeout: detach +
            # invalidate the current checkout, and invalidate the
            # captured pool record in case rollback already returned
            # the poisoned connection to the pool.
            try:
                conn = db.connection()
                conn.detach()
                conn.invalidate()
            except Exception:
                pass
            try:
                if record is not None:
                    record.invalidate()
            except Exception:
                pass
            try:
                db.rollback()
            except Exception:
                pass

def _failure_audit_bounded(db, proc_start, ctx, action, resource_type,
                           resource_id, failure_reason):
    """Timeout-path failure audit (C2-I1-R3): same absolute processing
    deadline bounds the audit flush+commit; no fresh allowance after
    expiry. Returns True iff audit committed exactly once; on lock
    contention past the bound, rolls back and returns False so the
    caller reports the audit failure explicitly in the 503 detail
    instead of extending the request."""
    try:
        _bound_db_timeouts(db, proc_start)
        enqueue(db, ctx, action, resource_type, resource_id, "failed",
                failure_reason)
        db.commit()
        return True
    except Exception:
        try: db.rollback()
        except Exception: pass
        return False
    finally:
        _reset_db_timeouts(db)

@router.post("/muse/v1/tasks/{task_id}/artifacts", status_code=201)
async def upload_artifact(task_id: str, request: Request, db: Session = Depends(get_db)):
    ctx = request.scope.get("amos_principal")
    if ctx is None:  # middleware bypassed (should not happen): fail closed
        raise HTTPException(401, detail={"code": "unauthorized"})
    form = await request.form()  # body receive complete after this
    proc_start = time.monotonic()  # 10s processing budget starts here
    extra = set(form.keys()) - ALLOWED_FIELDS
    if extra:
        deny(db, ctx, "artifact.upload", task_id, 422, "unexpected_field")
    for f in ("file", "lease_id", "fencing_token", "idempotency_key", "content_type"):
        if f not in form or (f != "file" and not str(form[f]).strip()):
            deny(db, ctx, "artifact.upload", task_id, 422, "missing_field")
    idem = str(form["idempotency_key"])
    if not (1 <= len(idem) <= 128):
        deny(db, ctx, "artifact.upload", task_id, 422, "invalid_idempotency_key")
    try:
        fencing = int(str(form["fencing_token"]))
    except ValueError:
        deny(db, ctx, "artifact.upload", task_id, 422, "invalid_fencing_token")
    upload = form["file"]
    if not hasattr(upload, "read"):
        deny(db, ctx, "artifact.upload", task_id, 422, "missing_field")
    filename = sanitize_filename(getattr(upload, "filename", "file"))
    fd, spool_path = tempfile.mkstemp(dir=spool_dir(), prefix="up-")
    size = 0; h = hashlib.sha256(); stored_key = None; storage = get_storage()
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk: break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, detail={"code": "payload_too_large"})
                h.update(chunk); out.write(chunk)
        if size == 0:
            deny(db, ctx, "artifact.upload", task_id, 422, "empty_file")
        _check_budget(proc_start)
        # test-only fault injection: slow processing stage (cf. barrier hooks)
        _delay = float(os.environ.get("AMOS_TEST_PROCESS_DELAY_S", "0") or 0)
        if _delay:
            _end = min(time.monotonic() + _delay, proc_start + process_budget())
            while time.monotonic() < _end:
                time.sleep(min(0.05, _end - time.monotonic()))
        try:
            ct = check_content(str(form["content_type"]), spool_path, size)
        except HTTPException:
            deny(db, ctx, "artifact.upload", task_id, 415, "unsupported_media_type")
        _check_budget(proc_start)
        sha = h.hexdigest()
        _bound_db_timeouts(db, proc_start)
        t = validate_lease(db, ctx, task_id, str(form["lease_id"]), fencing, "artifact.upload")
        if t.cancel_requested:
            deny(db, ctx, "artifact.upload", task_id, 409, "cancel_requested")
        _check_budget(proc_start)
        existing = db.query(Artifact).filter_by(task_id=task_id, idempotency_key=idem).first()
        if existing is not None:
            if existing.sha256 == sha:
                enqueue(db, ctx, "artifact.upload", "artifact", existing.artifact_id,
                        "success", "idempotent_replay")
                _check_budget(proc_start)  # timer covers the commit below
                _bound_db_timeouts(db, proc_start)
                db.commit()
                _check_budget(proc_start)
                return JSONResponse(status_code=200, content=_art_out(existing))
            deny(db, ctx, "artifact.upload", task_id, 409, "idempotency_conflict")
        # FRR-R1-1: end the read transaction before the storage write.
        # Holding it across the put made concurrent uploads pile up on
        # SQLite's single-writer lock (reader SHARED vs committer
        # EXCLUSIVE) until busy_timeout expired into a bare 500. The
        # lease is re-validated in the final write transaction below,
        # so expiry/cancel during the put is still caught.
        owner_id, execution_id = t.owner_principal_id, t.execution_id
        db.rollback()
        artifact_id = uuid.uuid4().hex
        key = f"{artifact_id}/{filename}"
        stored_key = key  # cleanup target even if write times out
        try:
            _put_bounded(storage, key, spool_path, size, sha,
                         proc_start + process_budget())
        except _ProcessBudgetExceeded:
            raise
        except Exception:
            db.rollback()
            _delete_bounded(storage, key); stored_key = None
            enqueue(db, ctx, "artifact.upload", "task", task_id, "failed", "storage_unavailable")
            db.commit()
            raise HTTPException(503, detail={"code": "storage_unavailable"})
        barrier = os.environ.get("AMOS_TEST_UPLOAD_BARRIER_FILE")
        if barrier:
            open(barrier, "w").write(key); time.sleep(3600)
        _check_budget(proc_start)  # slow storage exceeding budget: clean up below
        # Final write transaction, retried on transient lock contention
        # (FRR-R1-1) within the remaining processing budget. Each
        # attempt re-validates the lease and the idempotency key in a
        # fresh transaction, so a concurrent winner replays as 200 and
        # lease expiry/cancel during the put denies with cleanup.
        attempt = 0
        while True:
            attempt += 1
            try:
                _bound_db_timeouts(db, proc_start)
                t = validate_lease(db, ctx, task_id, str(form["lease_id"]),
                                   fencing, "artifact.upload")
                if t.cancel_requested:
                    deny(db, ctx, "artifact.upload", task_id, 409,
                         "cancel_requested")
                owner_id, execution_id = t.owner_principal_id, t.execution_id
                winner = db.query(Artifact).filter_by(
                    task_id=task_id, idempotency_key=idem).first()
                if winner is not None:
                    if winner.sha256 == sha:
                        _delete_bounded(storage, key)
                        stored_key = None
                        enqueue(db, ctx, "artifact.upload", "artifact",
                                winner.artifact_id, "success",
                                "idempotent_replay")
                        _check_budget(proc_start)
                        _bound_db_timeouts(db, proc_start)
                        db.commit()
                        return JSONResponse(status_code=200,
                                            content=_art_out(winner))
                    deny(db, ctx, "artifact.upload", task_id, 409,
                         "idempotency_conflict")
                art = Artifact(artifact_id=artifact_id, task_id=task_id,
                               filename=filename, media_type=ct, sha256=sha,
                               size_bytes=size, storage_backend=storage.name,
                               storage_key=key, verification_status="verified",
                               source="upload", owner_principal_id=owner_id,
                               idempotency_key=idem, execution_id=execution_id,
                               uploaded_by_principal_id=ctx.principal_id)
                db.add(art)
                enqueue(db, ctx, "artifact.upload", "artifact", artifact_id,
                        execution_id=execution_id)
                _check_budget(proc_start)  # budget gate immediately before commit
                _bound_db_timeouts(db, proc_start)
                db.commit()  # metadata + audit commit inside the budget timer
                break
            except _ProcessBudgetExceeded:
                raise
            except HTTPException:
                # Lease deny after the put: stored bytes must not orphan.
                db.rollback()
                if stored_key:
                    _delete_bounded(storage, key)
                    stored_key = None
                raise
            except IntegrityError:
                db.rollback()
                _delete_bounded(storage, key)
                stored_key = None
                winner = db.query(Artifact).filter_by(
                    task_id=task_id, idempotency_key=idem).first()
                if winner is not None and winner.sha256 == sha:
                    return JSONResponse(status_code=200,
                                        content=_art_out(winner))
                raise HTTPException(409, detail={"code": "idempotency_conflict"})
            except (OperationalError, AuditUnavailable) as e:
                db.rollback()
                if _is_lock_error(e) and \
                        time.monotonic() - proc_start < process_budget():
                    time.sleep(min(0.05 * attempt, 0.5))
                    continue
                _delete_bounded(storage, key)
                stored_key = None
                raise HTTPException(503, detail={"code": "audit_unavailable"})
            except Exception:
                db.rollback()
                _delete_bounded(storage, key)
                stored_key = None
                raise HTTPException(503, detail={"code": "audit_unavailable"})
        stored_key = None  # committed: bytes belong to the metadata row
        if time.monotonic() - proc_start > process_budget():
            # Commit landed complete (not half-visible) but over budget:
            # 503 retryable; same-key retry returns 200 original.
            raise HTTPException(503, detail={"code": "process_budget_exceeded"})
        db.refresh(art)
        return JSONResponse(status_code=201, content=_art_out(art))
    except _ProcessBudgetExceeded:
        _t_exceeded = time.monotonic()
        db.rollback()
        if stored_key:
            _delete_bounded(storage, stored_key)
        audit_written = _failure_audit_bounded(
            db, proc_start, ctx, "artifact.upload", "task", task_id,
            "process_budget_exceeded")
        raise HTTPException(503, detail=_timeout_detail(
            proc_start, audit_written, [("to_exceeded", _t_exceeded)]))
    finally:
        # C2-I1-R4: every exit after _bound_db_timeouts (success,
        # idempotent replay, deny, storage/audit failure, timeout)
        # restores the pooled connection's busy_timeout.
        _reset_db_timeouts(db)
        try: os.unlink(spool_path)
        except OSError: pass

class _SpoolStreamingResponse(Response):
    """Download byte sending with 120s send deadline + 150s total
    (C2-I1); spool removed on completion, timeout and disconnect."""
    def __init__(self, spool_path, media_type, headers, start):
        super().__init__(content=b"", media_type=media_type, headers=headers)
        self.spool_path = spool_path
        self.start = start
    async def __call__(self, scope, receive, send):
        send_start = time.monotonic()
        disconnected = asyncio.Event()
        async def _watch_disconnect():
            try:
                while True:
                    msg = await receive()
                    if msg["type"] == "http.disconnect":
                        disconnected.set(); return
            except Exception:
                disconnected.set()
        watcher = asyncio.ensure_future(_watch_disconnect())
        try:
            await send({"type": "http.response.start", "status": 200,
                        "headers": self.raw_headers})
            with open(self.spool_path, "rb") as f:
                while True:
                    chunk = f.read(262144)
                    if not chunk:
                        break
                    if disconnected.is_set():
                        return
                    remaining = min(send_deadline() - (time.monotonic() - send_start),
                                    total_deadline() - (time.monotonic() - self.start))
                    if remaining <= 0:
                        return  # send/total deadline: abort, spool cleaned below
                    try:
                        await asyncio.wait_for(
                            send({"type": "http.response.body", "body": chunk,
                                  "more_body": True}), timeout=remaining)
                    except (TimeoutError, asyncio.TimeoutError):
                        return
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        finally:
            watcher.cancel()
            try: os.unlink(self.spool_path)
            except OSError: pass

@router.get("/chatgpt/v1/artifacts/{artifact_id}/download")
async def download_artifact(artifact_id: str, request: Request,
                            ctx=Depends(require_principal(["chatgpt"], ["artifacts:read-own"])),
                            db: Session = Depends(get_db)):
    start = request.scope.get("amos_request_start") or time.monotonic()
    proc_start = time.monotonic()  # verify stage inside 10s budget
    a = db.get(Artifact, artifact_id)
    task = db.get(Task, a.task_id) if a and a.task_id else None
    if a is None or a.owner_principal_id != ctx.principal_id or task is None \
            or task.owner_principal_id != ctx.principal_id:
        enqueue(db, ctx, "artifact.download", "artifact", artifact_id, "denied",
                "not_owner_or_missing"); db.commit()
        raise HTTPException(404, detail={"code": "not_found"})
    if not a.storage_key:
        enqueue(db, ctx, "artifact.download", "artifact", artifact_id, "failed",
                "no_bytes"); db.commit()
        raise HTTPException(503, detail={"code": "storage_unavailable"})
    if _spool_total() > SPOOL_TOTAL_MAX:
        raise HTTPException(503, detail={"code": "spool_capacity"})
    storage = get_storage()
    fd, spool_path = tempfile.mkstemp(dir=spool_dir(), prefix="dl-")
    size = 0; h = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as out:
            size = _read_bounded(storage, a.storage_key,
                                 proc_start + process_budget(), out, h)
        _check_budget(proc_start)
    except _ProcessBudgetExceeded:
        _t_exceeded = time.monotonic()
        os.unlink(spool_path)
        db.rollback()
        audit_written = _failure_audit_bounded(
            db, proc_start, ctx, "artifact.download", "artifact", artifact_id,
            "process_budget_exceeded")
        raise HTTPException(503, detail=_timeout_detail(
            proc_start, audit_written, [("to_exceeded", _t_exceeded)]))
    except HTTPException:
        os.unlink(spool_path); raise
    except Exception:
        os.unlink(spool_path)
        enqueue(db, ctx, "artifact.download", "artifact", artifact_id, "failed",
                "storage_unavailable"); db.commit()
        raise HTTPException(503, detail={"code": "storage_unavailable"})
    if size != a.size_bytes or h.hexdigest() != a.sha256:
        os.unlink(spool_path)
        enqueue(db, ctx, "artifact.download", "artifact", artifact_id, "failed",
                "integrity_check_failed"); db.commit()
        raise HTTPException(503, detail={"code": "integrity_check_failed"})
    try:
        _bound_db_timeouts(db, proc_start)  # before enqueue: its flush can block
        enqueue(db, ctx, "artifact.download", "artifact", artifact_id)
        db.commit()  # audit commit inside processing budget timer
    except Exception:
        try: db.rollback()
        except Exception: pass
        try: os.unlink(spool_path)
        except OSError: pass
        raise HTTPException(503, detail={"code": "audit_unavailable"})
    finally:
        # C2-I1-R4: restore even when enqueue/commit raises, so the
        # pooled connection never carries this request's bound.
        _reset_db_timeouts(db)
    if time.monotonic() - proc_start > process_budget():
        os.unlink(spool_path)
        raise HTTPException(503, detail={"code": "process_budget_exceeded"})
    return _SpoolStreamingResponse(
        spool_path, a.media_type or "application/octet-stream",
        {"Content-Disposition": content_disposition(a.filename),
         "X-Artifact-Sha256": a.sha256 or "",
         "Content-Length": str(size)}, start)
