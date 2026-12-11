"""P0-B principal authentication. Tokens are opaque; only HMAC hashes stored.
Pepper comes from env AMOS_PEPPER_V<n> (never DB, never logged)."""
import hashlib, hmac, os, secrets, uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session
from .db import get_db
from .models import Credential, Principal

AUDIENCE = "amos-hub"
DEFAULT_SCOPES = {
    "chatgpt": ["tasks:create", "tasks:read-own", "tasks:cancel-own", "artifacts:read-own"],
    "muse": ["tasks:claim", "tasks:execute", "artifacts:write"],
    "admin": ["agents:read", "agents:write", "providers:read", "providers:write", "config:read", "config:write", "principals:read", "principals:write", "credentials:read", "credentials:write", "audit:read", "audit:replay", "admin:audit:read", "admin:principals",
              "admin:credentials", "admin:config", "admin:tasks:read",
              "admin:tasks:create-for", "admin:tasks:cancel", "admin:tasks:transfer",
              "admin:artifacts:delete", "admin:tasks:write", "admin:tasks:execute",
              "admin:artifacts:write", "admin:coordinator:execute", "admin:adapters:submit"],
}

def _pepper(version: int) -> bytes:
    v = os.environ.get(f"AMOS_PEPPER_V{version}", "")
    if not v:
        raise RuntimeError(f"AMOS_PEPPER_V{version} not configured")
    return v.encode()

def current_pepper_version() -> int:
    return int(os.environ.get("AMOS_PEPPER_CURRENT", "1"))

def hash_token(token: str, version: int) -> str:
    return hmac.new(_pepper(version), token.encode(), hashlib.sha256).hexdigest()

def issue_credential(db: Session, principal: Principal, scopes=None, ttl_days=90, rotation_version=1):
    token = secrets.token_urlsafe(32)
    ver = current_pepper_version()
    cred = Credential(principal_id=principal.id, token_hash=hash_token(token, ver),
                      pepper_version=ver, audience=AUDIENCE,
                      scopes=scopes or DEFAULT_SCOPES[principal.type],
                      expires_at=datetime.now(timezone.utc) + timedelta(days=ttl_days),
                      rotation_version=rotation_version)
    db.add(cred); db.flush()
    return cred, token  # token returned once to caller, never stored/logged

@dataclass
class PrincipalContext:
    principal_id: str
    principal_type: str
    scopes: list
    correlation_id: str

def _err(status, code):
    return HTTPException(status_code=status, detail={"code": code})

def authenticate(db: Session, authorization: str | None) -> PrincipalContext:
    if not authorization or not authorization.startswith("Bearer "):
        raise _err(401, "unauthorized")
    token = authorization[7:]
    cred = None
    # try configured pepper versions (current + previous for rotation window)
    for ver in {current_pepper_version(), current_pepper_version() - 1}:
        if ver < 1: continue
        try: h = hash_token(token, ver)
        except RuntimeError: continue
        cred = db.query(Credential).filter_by(token_hash=h).first()
        if cred: break
    if cred is None or cred.revoked_at is not None or cred.audience != AUDIENCE:
        raise _err(401, "unauthorized")
    now = datetime.now(timezone.utc)
    exp = cred.expires_at
    if exp is not None and exp.tzinfo is None: exp = exp.replace(tzinfo=timezone.utc)
    if exp is not None and now >= exp:
        raise _err(410, "credential_expired")  # CC-01 ruling
    principal = db.get(Principal, cred.principal_id)
    if principal is None or principal.status != "active":
        raise _err(401, "unauthorized")
    cred.last_used_at = now
    return PrincipalContext(principal.id, principal.type, list(cred.scopes or []), uuid.uuid4().hex)

def _audit_rejection(db, authorization, reason, ctx=None):
    """Persist rejection audit; fail closed 503 if audit unavailable."""
    import hashlib as _h
    from .audit_outbox import enqueue
    class Anon:
        principal_id = ctx.principal_id if ctx else None
        principal_type = ctx.principal_type if ctx else "anonymous"
        correlation_id = ctx.correlation_id if ctx else uuid.uuid4().hex
    fp = _h.sha256((authorization or "").encode()).hexdigest()[:12] if authorization else None
    try:
        enqueue(db, Anon(), "auth.rejected", "credential", fp, "denied", reason)
        db.commit()
    except Exception:
        db.rollback()
        raise _err(503, "audit_unavailable")

def require_principal(types=None, scopes=None):
    def dep(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
        try:
            ctx = authenticate(db, authorization)
        except HTTPException as e:
            code = (e.detail or {}).get("code", "unauthorized") if isinstance(e.detail, dict) else "unauthorized"
            _audit_rejection(db, authorization, code)
            raise
        if types and ctx.principal_type not in types:
            _audit_rejection(db, authorization, "principal_type_mismatch", ctx)
            raise _err(403, "forbidden")
        if scopes and not set(scopes).issubset(set(ctx.scopes)):
            _audit_rejection(db, authorization, "scope_insufficient", ctx)
            raise _err(403, "forbidden")
        return ctx
    return dep
