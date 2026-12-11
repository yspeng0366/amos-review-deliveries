"""Agent Registry service. All state changes write an AuditLog row. No secrets are ever logged."""
import json
from pathlib import Path
from datetime import datetime, timezone
import jsonschema
from sqlalchemy.orm import Session
from .models import Agent, AgentCapability, AuditLog, AGENT_STATUSES, ADAPTER_TYPES

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "agent-manifest.schema.json"
CAPABILITY_DIRECTIONS = ["inbound_to_agent", "agent_to_tool", "agent_to_agent", "human_handoff"]

class RegistryError(ValueError):
    pass

class RegistryConflict(RegistryError):
    """CAS conflict: expected revision no longer current (Rev5)."""
    def __init__(self, agent_id, current_revision, current_status):
        super().__init__(f"registry conflict for {agent_id}: current revision={current_revision} status={current_status}")
        self.current_revision = current_revision
        self.current_status = current_status

def _claim(db, agent_id, expected_revision=None, allow_revoked=False):
    """Atomically claim one registry write (Rev5, D-REV4-1).

    Single conditional UPDATE bumps revision and takes the row write
    lock (PG row lock / SQLite write lock) for the rest of the txn.
    With expected_revision, a stale writer matches 0 rows -> conflict,
    never a lost update. Without it (legacy clients), the claim is
    still atomic on the fresh row: writers serialize on the row and
    mutate fresh state, never a stale ORM snapshot (session expired).
    Returns the fresh Agent (revision already bumped)."""
    from sqlalchemy import update as sa_update
    db.expire_all()
    conds=[Agent.agent_id==agent_id]
    if expected_revision is not None:
        conds.append(Agent.revision==expected_revision)
    if not allow_revoked:
        conds.append(Agent.status!="revoked")
    res=db.execute(sa_update(Agent).where(*conds).values(revision=Agent.revision+1))
    if res.rowcount!=1:
        db.rollback(); db.expire_all()
        cur=db.get(Agent, agent_id)
        if cur is None: raise RegistryError(f"agent not found: {agent_id}")
        if cur.status=="revoked" and not allow_revoked:
            raise RegistryError("revoked agent cannot be modified; re-register instead")
        raise RegistryConflict(agent_id, cur.revision, cur.status)
    db.expire_all()
    return db.get(Agent, agent_id)

def _audit(db, action, agent_id, detail=None, actor="system"):
    db.add(AuditLog(actor=actor, action=action, agent_id=agent_id, detail=detail or {}))

def validate_manifest(manifest: dict):
    schema = json.loads(SCHEMA_PATH.read_text())
    # FormatChecker enabled: fields declared with format: uri / date-time
    # in the schema are actually checked, not just typed.
    jsonschema.validate(manifest, schema, format_checker=jsonschema.FormatChecker())

def is_valid_evidence_uri(value) -> bool:
    """Explicit strict URI check (the FormatChecker alone depends on
    optional validator packages, so business code verifies itself):
    absolute http/https URI with a host."""
    if not isinstance(value, str) or not value:
        return False
    from urllib.parse import urlparse
    p = urlparse(value)
    return p.scheme in ("http", "https") and bool(p.netloc) and " " not in value

def _validate_agent_row(db, a: Agent):
    """Re-validate the full stored manifest after any modification."""
    from .schemas import agent_to_out
    db.flush(); db.refresh(a)
    out = agent_to_out(a)
    validate_manifest({k: out[k] for k in ("agent_id","display_name","provider","product_version","adapter_type","status","capabilities","auth")})

def validate_capabilities(caps: list[dict]):
    for c in caps:
        if c.get("direction", "inbound_to_agent") not in CAPABILITY_DIRECTIONS:
            raise RegistryError(f"invalid capability direction: {c.get('direction')}")
        if not c.get("name"):
            raise RegistryError("capability name is required")
        # Any supplied evidence_url must be a valid URI, verified or not.
        ev = c.get("evidence_url")
        if ev is not None and not is_valid_evidence_uri(ev):
            raise RegistryError(f"invalid evidence_url URI: {ev!r}")
        # An external agent's machine capability may only be marked verified
        # with evidence. manual_handoff is our own human process, exempt.
        if c.get("verified") and c["name"] != "manual_handoff" and not c.get("evidence_url"):
            raise RegistryError(
                f"capability '{c['name']}' cannot be marked verified without evidence_url")

def register_agent(db: Session, data: dict, actor="system") -> Agent:
    # secret_ref: references only (env:NAME / vault://...). Validated here
    # at the service layer as well as in the API schemas, so direct service
    # callers cannot bypass it. The error never echoes the submitted value.
    try:
        from .secret_ref import validate_secret_ref
        validate_secret_ref(data.get("secret_ref"))
    except ValueError as e:
        raise RegistryError(str(e))
    if data.get("adapter_type", "manual_handoff") not in ADAPTER_TYPES:
        raise RegistryError(f"unknown adapter_type: {data.get('adapter_type')}")
    if db.get(Agent, data["agent_id"]):
        raise RegistryError(f"agent already exists: {data['agent_id']}")
    caps = data.pop("capabilities", [])
    validate_capabilities(caps)
    a = Agent(status="unverified", **{k: v for k, v in data.items() if k in
        ("agent_id","display_name","provider","product_version","adapter_type","auth_method","secret_ref","scopes","limits","known_limits")})
    db.add(a); db.flush()
    for c in caps:
        db.add(AgentCapability(agent_id=a.agent_id, **c))
    try:
        _validate_agent_row(db, a)
    except Exception:
        db.rollback(); raise
    _audit(db, "agent.register", a.agent_id, {"adapter_type": a.adapter_type})
    db.commit(); db.refresh(a)
    return a

def update_agent(db: Session, agent_id: str, data: dict, actor="system", expected_revision=None) -> Agent:
    data = dict(data)
    if expected_revision is None:
        expected_revision = data.pop("expected_revision", None)
    else:
        data.pop("expected_revision", None)
    # validate before claiming so bad input does not bump revision
    _pre = db.get(Agent, agent_id)
    if not _pre: raise RegistryError(f"agent not found: {agent_id}")
    db.expire_all()
    if "adapter_type" in data and data["adapter_type"] is not None and data["adapter_type"] not in ADAPTER_TYPES:
        raise RegistryError(f"unknown adapter_type: {data['adapter_type']}")
    if data.get("secret_ref") is not None:
        try:
            from .secret_ref import validate_secret_ref
            validate_secret_ref(data["secret_ref"])
        except ValueError as e:
            raise RegistryError(str(e))
    a = _claim(db, agent_id, expected_revision)
    for k, v in data.items():
        if v is not None and k in ("display_name","provider","product_version","adapter_type","auth_method","secret_ref","scopes","limits","known_limits"):
            setattr(a, k, v)
    try:
        _validate_agent_row(db, a)
    except Exception:
        db.rollback(); raise
    _audit(db, "agent.update", agent_id, {"fields": sorted(data.keys())})
    db.commit(); db.refresh(a)
    return a

def set_status(db: Session, agent_id: str, status: str, actor="system", expected_revision=None) -> Agent:
    if status not in AGENT_STATUSES: raise RegistryError(f"invalid status: {status}")
    _pre = db.get(Agent, agent_id)
    if not _pre: raise RegistryError(f"agent not found: {agent_id}")
    if _pre.status == "revoked" and status != "revoked":
        raise RegistryError("revoked agent cannot return to a live status via the status endpoint; re-register instead")
    db.expire_all()
    a = _claim(db, agent_id, expected_revision, allow_revoked=(status=="revoked"))
    if a.status == "revoked" and status != "revoked":
        db.rollback(); raise RegistryError("revoked agent cannot return to a live status via the status endpoint; re-register instead")
    a.status = status
    if status != "healthy":
        # Invariant on every write path: leaving healthy clears
        # submit.verified in the same transaction (D-REV3-1).
        for c in a.capabilities:
            if c.name == "submit" and c.verified:
                c.verified = False
    if status in ("healthy", "configured"):
        a.verified_at = datetime.now(timezone.utc)
    try:
        _validate_agent_row(db, a)
    except Exception:
        db.rollback(); raise
    _audit(db, f"agent.status.{status}", agent_id, {})
    db.commit(); db.refresh(a)
    return a

def disable_agent(db, agent_id, actor="system", expected_revision=None): return set_status(db, agent_id, "disabled", actor, expected_revision)
def revoke_agent(db, agent_id, actor="system", expected_revision=None): return set_status(db, agent_id, "revoked", actor, expected_revision)

def _check_submit_invariant(status, caps):
    for c in caps:
        if c.get("name") == "submit" and c.get("verified") and status != "healthy":
            raise RegistryError("submit.verified=true requires status=healthy")

def replace_capabilities(db: Session, agent_id: str, caps: list[dict], actor="system", expected_revision=None) -> Agent:
    validate_capabilities(caps)
    a = _claim(db, agent_id, expected_revision)
    try:
        _check_submit_invariant(a.status, caps)
    except Exception:
        db.rollback(); raise
    for old in list(a.capabilities): db.delete(old)
    db.flush()
    for c in caps: db.add(AgentCapability(agent_id=agent_id, **c))
    try:
        _validate_agent_row(db, a)
    except Exception:
        db.rollback(); raise
    _audit(db, "agent.capabilities.replace", agent_id, {"count": len(caps)})
    db.commit(); db.refresh(a)
    return a

def list_agents(db: Session, status: str | None = None):
    q = db.query(Agent)
    if status: q = q.filter(Agent.status == status)
    return q.order_by(Agent.agent_id).all()

def get_agent(db: Session, agent_id: str):
    return db.get(Agent, agent_id)

def transition_agent(db: Session, agent_id: str, expected_revision: int,
                     expected_status: str, new_status: str,
                     caps: list[dict], actor="system") -> Agent:
    """Atomic CAS registry transition (Lane D Rev4, D-REV3-1).

    One DB transaction: conditional UPDATE on (agent_id, revision,
    status) + capability replacement + audit. A concurrent writer
    bumps revision, so the loser's UPDATE matches 0 rows -> conflict,
    never a silent overwrite and never non-healthy+verified=true."""
    if new_status not in AGENT_STATUSES:
        raise RegistryError(f"invalid status: {new_status}")
    validate_capabilities(caps)
    _check_submit_invariant(new_status, caps)
    from sqlalchemy import update as sa_update
    now = datetime.now(timezone.utc)
    values = {"status": new_status, "revision": Agent.revision + 1}
    if new_status in ("healthy", "configured"):
        values["verified_at"] = now
    res = db.execute(sa_update(Agent).where(
        Agent.agent_id == agent_id,
        Agent.revision == expected_revision,
        Agent.status == expected_status,
        Agent.status != "revoked",
    ).values(**values))
    if res.rowcount != 1:
        db.rollback()
        cur = db.get(Agent, agent_id)
        if cur is None:
            raise RegistryError(f"agent not found: {agent_id}")
        raise RegistryConflict(agent_id, cur.revision, cur.status)
    a = db.get(Agent, agent_id)
    for old in list(a.capabilities):
        db.delete(old)
    db.flush()
    for c in caps:
        db.add(AgentCapability(agent_id=agent_id, **c))
    try:
        _validate_agent_row(db, a)
    except Exception:
        db.rollback(); raise
    _audit(db, "agent.transition", agent_id,
           {"from_status": expected_status, "to_status": new_status,
            "expected_revision": expected_revision})
    db.commit(); db.refresh(a)
    return a
