from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from .db import get_db
from .auth import require_admin
from .models import ReviewTask, Verdict, AuditLog, Task
r=APIRouter(dependencies=[Depends(require_admin)])
from pydantic import Field, field_validator
import re
class Create(BaseModel):
 task_id:str=Field(min_length=1,max_length=64); version_id:str=Field(min_length=1,max_length=64); source_sha:str; manifest_ref:str|None=Field(default=None,max_length=500)
 @field_validator("source_sha")
 @classmethod
 def _sha(cls,v):
  if not re.fullmatch(r"[0-9a-f]{64}",v): raise ValueError("sha256 hex required")
  return v
class Submit(BaseModel):
    version_id:str=Field(min_length=1,max_length=64)
    source_sha:str=Field(pattern=r"^[0-9a-f]{64}$")
    verdict:str
    findings:list[str]=Field(default_factory=list,max_length=50)
    evidence_refs:list[str]=Field(default_factory=list,max_length=50)
    spec_version:str=Field(default="1",max_length=32)
    @field_validator('findings','evidence_refs')
    @classmethod
    def _items(cls,v):
        if not all(isinstance(x,str) and x.strip() and len(x)<=2000 for x in v): raise ValueError("bad item")
        return v
def out(t): return {"id":t.id,"task_id":t.task_id,"version_id":t.version_id,"source_sha":t.source_sha,"state":t.state,"rework_task_id":t.rework_task_id}
@r.post("/reviews",status_code=201)
def create(b:Create,db:Session=Depends(get_db)):
    e=db.query(ReviewTask).filter_by(task_id=b.task_id,version_id=b.version_id).first()
    if e:
        if e.source_sha!=b.source_sha: raise HTTPException(409,"version immutable")
        return out(e)
    t=ReviewTask(**b.model_dump()); db.add(t); db.add(AuditLog(actor="admin",action="review.create",detail={"task_id":b.task_id}))
    try: db.commit()
    except IntegrityError as e:
        cn=getattr(getattr(e.orig,'diag',None),'constraint_name',None)
        cols=set(re.findall(r'review_tasks\.(\w+)',str(e.orig))) if 'UNIQUE constraint failed' in str(e.orig) else set()
        ok=(cn=='uq_review_version') or cols=={'task_id','version_id'}
        if not ok: db.rollback(); raise
        db.rollback(); e=db.query(ReviewTask).filter_by(task_id=b.task_id,version_id=b.version_id).first()
        if e and e.source_sha==b.source_sha: return out(e)
        raise HTTPException(409,"version conflict")
    return out(t)
@r.get("/reviews")
def lst(state:str|None=None,db:Session=Depends(get_db)):
    q=db.query(ReviewTask)
    if state: q=q.filter_by(state=state)
    return [out(t) for t in q.all()]
@r.get("/reviews/{rid}")
def get(rid:str,db:Session=Depends(get_db)):
    t=db.get(ReviewTask,rid)
    if not t: raise HTTPException(404)
    return out(t)
@r.post("/reviews/{rid}/start")
def start(rid:str,db:Session=Depends(get_db)):
    t=db.query(ReviewTask).filter_by(id=rid).with_for_update().first()
    if not t or t.state!="REVIEW_PENDING": raise HTTPException(409,"illegal transition")
    t.state="IN_PROGRESS"; db.add(AuditLog(actor="admin",action="review.start",detail={"id":rid})); db.commit(); return out(t)
@r.post("/reviews/{rid}/verdict")
def verdict(rid:str,b:Submit,db:Session=Depends(get_db)):
    t=db.query(ReviewTask).filter_by(id=rid).with_for_update().first()
    if not t: raise HTTPException(404)
    if b.verdict not in ("PASS","FAIL","NEEDS_INFO"): raise HTTPException(422,"bad verdict")
    if b.version_id!=t.version_id or b.source_sha!=t.source_sha: raise HTTPException(409,"sha/version mismatch")
    if t.state not in ("REVIEW_PENDING","IN_PROGRESS"): raise HTTPException(409,"terminal")
    v=Verdict(review_task_id=rid,reviewer="admin",**b.model_dump()); db.add(v); t.state=b.verdict
    if b.verdict=="FAIL":
        orig=db.get(Task,t.task_id)
        if not orig: db.rollback(); raise HTTPException(409,"orig task missing")
        db.flush()
        rw=Task(parent_task_id=orig.parent_task_id,title=orig.title,objective=orig.objective,requester=orig.requester,required_agents=list(orig.required_agents or []),plan=dict(orig.plan or {}),status="draft",payload={**(orig.payload or {}),"isolated_copy":True,"review_task_id":rid,"orig_task_id":t.task_id,"version_id":t.version_id,"source_sha":t.source_sha,"failed_verdict_id":v.id,"findings":b.findings,"evidence_refs":b.evidence_refs}); db.add(rw); db.flush(); t.rework_task_id=rw.task_id
    db.add(AuditLog(actor="admin",action="review.verdict",detail={"id":rid,"verdict":b.verdict}))
    db.commit(); return {"verdict":b.verdict,"state":t.state,"rework_task_id":t.rework_task_id}
@r.get("/reviews/{rid}/history")
def hist(rid:str,db:Session=Depends(get_db)):
    return [{"verdict":v.verdict,"reviewer":v.reviewer,"source_sha":v.source_sha} for v in db.query(Verdict).filter_by(review_task_id=rid).all()]

@r.post("/reviews/{rid}/cancel")
def cancel(rid:str,db:Session=Depends(get_db)):
    t=db.query(ReviewTask).filter_by(id=rid).with_for_update().first()
    if not t or t.state not in ("REVIEW_PENDING","IN_PROGRESS"): raise HTTPException(409)
    t.state="CANCELLED"; db.add(AuditLog(actor="admin",action="review.cancel",detail={"id":rid})); db.commit(); return out(t)
