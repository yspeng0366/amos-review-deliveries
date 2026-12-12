# Isolated in-container proof (Rev3, exact test identity):
# busy submit writes defer event detail.turn_id equal to the deferred
# adapter_turns PK. In-memory DB, fake transport. Run inside production
# container amos-amos-api-1 via: docker exec -i amos-amos-api-1 python3 -
# with this file on stdin. No production DB writes, no real task dispatch.
import os
os.environ.setdefault("DATABASE_URL", "sqlite://")
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.models import Base, AdapterTurn, TaskEvent
from app.tasks import TaskService
from app.adapters.base import ConversationBusyError
eng = create_engine("sqlite://")
Base.metadata.create_all(eng)
db = sessionmaker(bind=eng)()
try:
    from app.models import Agent
    db.add(Agent(agent_id="cue", adapter_type="manus_cue", status="healthy",
                 config={}))
    db.commit()
except Exception as e:
    db.rollback(); print("agent seed note:", type(e).__name__)
svc = TaskService(db)
TID = "b" * 32
class BusyAdapter:
    def submit(self, env):
        db.add(AdapterTurn(id=TID, agent_id="cue", provider_ref="pref",
                           amos_task_id=env.get("task_id"), submitted_ms=1,
                           delivery_status="deferred", detail={}))
        db.commit()
        raise ConversationBusyError("busy", turn_id=TID, agent_id="cue")
svc.adapter_for = lambda agent_id, task_id=None: BusyAdapter()
t = svc.create(objective="isolated-verify", agent_id="cue")
tok = svc.acquire_lease(t.task_id, "w-verify")
t = svc.dispatch(t.task_id, "w-verify", tok)
ev = [e for e in svc.events(t.task_id)
      if e.event_type == "dispatch_deferred_conversation_busy"]
turn = db.get(AdapterTurn, TID)
print("task_status=", t.status)
print("defer_detail=", ev[0].detail if ev else None)
print("turn_pk=", turn.id, "delivery_status=", turn.delivery_status)
assert ev and ev[0].detail["turn_id"] == turn.id
print("ISOLATED_PROOF_OK detail.turn_id == adapter_turns.id")
