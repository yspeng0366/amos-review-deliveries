"""P0-C2 Artifact upload/download (scheme Rev5).

Auth-before-body ASGI middleware for upload; spool receive with
120s/idle-15s/150s budgets (contract addendum); magic check;
seven-tuple + idempotency inside task row lock; download
verify-then-send via bounded spool.
"""
import asyncio, hashlib, json, os, re, tempfile, threading, time, uuid
from datetime import datetime, timezone
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from .db import get_db, SessionLocal
from .models import Artifact, Task
from .principal_auth import authenticate, require_principal
from .audit_outbox import enqueue
from .lease import validate_lease, deny, EXT, aware
from .artifacts import _default_storage

router = APIRouter()
MAX_BYTES = 50 * 1024 * 1024
RECEIVE_DEADLINE = float(os.environ.get("ARTIFACT_RECEIVE_DEADLINE_S", "120"))
IDLE_TIMEOUT = float(os.environ.get("ARTIFACT_IDLE_TIMEOUT_S", "15"))
TOTAL_DEADLINE = float(os.environ.get("ARTIFACT_TOTAL_DEADLINE_S", "150"))
PROCESS_BUDGET = float(os.environ.get("ARTIFACT_PROCESS_BUDGET_S", "10"))
SPOOL_TOTAL_MAX = int(os.environ.get("ARTIFACT_SPOOL_TOTAL_MAX", str(512 * 1024 * 1024)))
UPLOAD_RE = re.compile(r"^/muse/v1/tasks/([^/]+)/artifacts$")
ALLOWED_FIELDS = {"file", "lease_id", "fencing_token", "idempotency_key", "content_type"}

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

# concurrency slots (in-process bound; DB rate limit is cross-process)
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

class UploadAuthMiddleware:
    """Pure ASGI: authenticate + scope + rate + CL precheck BEFORE body read."""
    def __init__(self, app):
        self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST" \
                or not UPLOAD_RE.match(scope.get("path", "")):
            return await self.app(scope, receive, send)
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
            # rate limit 120/min generic (cross-process bucket, own limit env)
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
        finally:
            db.close()
        scope["amos_principal"] = ctx
        start = time.monotonic(); state = {"bytes": 0, "last": start, "over": False}
        async def wrapped_receive():
            remaining = min(RECEIVE_DEADLINE - (time.monotonic() - start),
                            IDLE_TIMEOUT - (time.monotonic() - state["last"]))
            if remaining <= 0:
                raise TimeoutError("receive_deadline")
            msg = await asyncio.wait_for(receive(), timeout=remaining)
            if msg["type"] == "http.request":
                state["bytes"] += len(msg.get("body", b""))
                state["last"] = time.monotonic()
                if state["bytes"] > MAX_BYTES + 1024 * 1024:
                    state["over"] = True
                    raise OverflowError("payload_too_large")
            return msg
        scope["amos_receive_state"] = state
        try:
            await self.app(scope, wrapped_receive, send)
        except OverflowError:
            await _send_json(send, 413, "payload_too_large")
        except (TimeoutError, asyncio.TimeoutError):
            await _send_json(send, 408, "receive_timeout")
        finally:
            _release_slot(ctx.principal_id)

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
            with open(spool_path, "rb") as f:
                json.loads(f.read().decode("utf-8"))
        except Exception: bad()
    elif ct.startswith("text/") and len(ct) > 5:
        if any(head.startswith(m) for m in BINARY_MAGICS): bad()
        try:
            with open(spool_path, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk: break
                    if b"\x00" in chunk: bad()
                    chunk.decode("utf-8")
        except UnicodeDecodeError: bad()
    else:
        bad()
    return ct

def _art_out(a):
    return {"artifact_id": a.artifact_id, "task_id": a.task_id, "filename": a.filename,
            "content_type": a.media_type, "size_bytes": a.size_bytes, "sha256": a.sha256,
            "created_at": aware(a.created_at).isoformat() if a.created_at else None}

@router.post("/muse/v1/tasks/{task_id}/artifacts", status_code=201)
async def upload_artifact(task_id: str, request: Request, db: Session = Depends(get_db)):
    ctx = request.scope.get("amos_principal")
    if ctx is None:  # middleware bypassed (should not happen): fail closed
        raise HTTPException(401, detail={"code": "unauthorized"})
    form = await request.form()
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
    # spool receive (streaming copy, hash, size bound)
    fd, spool_path = tempfile.mkstemp(dir=spool_dir(), prefix="up-")
    size = 0; h = hashlib.sha256()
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
        proc_start = time.monotonic()
        try:
            ct = check_content(str(form["content_type"]), spool_path, size)
        except HTTPException:
            deny(db, ctx, "artifact.upload", task_id, 415, "unsupported_media_type")
        sha = h.hexdigest()
        storage = get_storage()
        # authorization + persistence in one txn under task row lock
        if db.bind.dialect.name == "postgresql":
            db.execute(text("SET LOCAL lock_timeout = '5s'"))
        t = validate_lease(db, ctx, task_id, str(form["lease_id"]), fencing, "artifact.upload")
        if t.cancel_requested:
            deny(db, ctx, "artifact.upload", task_id, 409, "cancel_requested")
        existing = db.query(Artifact).filter_by(task_id=task_id, idempotency_key=idem).first()
        if existing is not None:
            if existing.sha256 == sha:
                enqueue(db, ctx, "artifact.upload", "artifact", existing.artifact_id,
                        "success", "idempotent_replay")
                db.commit()
                return JSONResponse(status_code=200, content=_art_out(existing))
            deny(db, ctx, "artifact.upload", task_id, 409, "idempotency_conflict")
        artifact_id = uuid.uuid4().hex
        key = f"{artifact_id}/{filename}"
        # crash-test barrier: after put, before commit (env-gated)
        try:
            storage.put_stream(key, spool_path, size, sha)
        except Exception:
            db.rollback()
            enqueue(db, ctx, "artifact.upload", "task", task_id, "failed", "storage_unavailable")
            db.commit()
            raise HTTPException(503, detail={"code": "storage_unavailable"})
        barrier = os.environ.get("AMOS_TEST_UPLOAD_BARRIER_FILE")
        if barrier:
            open(barrier, "w").write(key); time.sleep(3600)
        if time.monotonic() - proc_start > PROCESS_BUDGET:
            try: storage.delete(key)
            except Exception: pass
            db.rollback()
            raise HTTPException(503, detail={"code": "process_budget_exceeded"})
        art = Artifact(artifact_id=artifact_id, task_id=task_id, filename=filename,
                       media_type=ct, sha256=sha, size_bytes=size,
                       storage_backend=storage.name, storage_key=key,
                       verification_status="verified", source="upload",
                       owner_principal_id=t.owner_principal_id, idempotency_key=idem,
                       execution_id=t.execution_id, uploaded_by_principal_id=ctx.principal_id)
        db.add(art)
        try:
            enqueue(db, ctx, "artifact.upload", "artifact", artifact_id,
                    execution_id=t.execution_id)
            db.commit()
        except IntegrityError:
            db.rollback()
            try: storage.delete(key)
            except Exception: pass
            winner = db.query(Artifact).filter_by(task_id=task_id, idempotency_key=idem).first()
            if winner is not None and winner.sha256 == sha:
                return JSONResponse(status_code=200, content=_art_out(winner))
            raise HTTPException(409, detail={"code": "idempotency_conflict"})
        except Exception:
            db.rollback()
            try: storage.delete(key)
            except Exception: pass
            raise HTTPException(503, detail={"code": "audit_unavailable"})
        db.refresh(art)
        return JSONResponse(status_code=201, content=_art_out(art))
    finally:
        try: os.unlink(spool_path)
        except OSError: pass

@router.get("/chatgpt/v1/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: str,
                      ctx=Depends(require_principal(["chatgpt"], ["artifacts:read-own"])),
                      db: Session = Depends(get_db)):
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
            for chunk in storage.open_read(a.storage_key):
                size += len(chunk); h.update(chunk); out.write(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(503, detail={"code": "integrity_check_failed"})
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
    enqueue(db, ctx, "artifact.download", "artifact", artifact_id); db.commit()
    from starlette.background import BackgroundTask
    return FileResponse(spool_path, media_type=a.media_type or "application/octet-stream",
                        headers={"Content-Disposition": content_disposition(a.filename),
                                 "X-Artifact-Sha256": a.sha256 or "",
                                 "Content-Length": str(size)},
                        background=BackgroundTask(lambda: os.path.exists(spool_path) and os.unlink(spool_path)))
