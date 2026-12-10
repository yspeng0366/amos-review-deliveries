"""DB-backed store for Manual Handoffs, over the manual_handoffs table.

Implements the small mapping surface the ManualHandoffAdapter needs
(get / __setitem__), with a fresh DB session per operation so a new
adapter instance — or a full app restart — sees previously stored
handoffs. Records are plain dicts at the adapter boundary.
"""
from .models import ManualHandoff

class DBHandoffStore:
    def __init__(self, session_factory):
        self._sf = session_factory

    def _to_dict(self, row):
        return {"agent_id": row.agent_id, "task_id": row.task_id, "objective": row.objective,
                "task_card": row.task_card, "status": row.status, "returned_result": row.returned_result}

    def get(self, ref, default=None):
        db = self._sf()
        try:
            row = db.get(ManualHandoff, ref)
            return self._to_dict(row) if row else default
        finally:
            db.close()

    def __getitem__(self, ref):
        v = self.get(ref)
        if v is None: raise KeyError(ref)
        return v

    def __setitem__(self, ref, record):
        # Status/result invariant, enforced at the persistence boundary:
        # returned requires a result; cancelled/waiting_user must not carry one as a result state.
        if record.get("status") == "returned" and not record.get("returned_result"):
            raise ValueError("invariant violated: status=returned requires returned_result")
        if record.get("status") == "cancelled":
            record = {**record, "returned_result": None}
        db = self._sf()
        try:
            row = db.get(ManualHandoff, ref)
            if row is None:
                row = ManualHandoff(provider_ref=ref, agent_id=record["agent_id"], task_id=record["task_id"],
                                    objective=record.get("objective", ""), task_card=record.get("task_card", ""),
                                    status=record.get("status", "waiting_user"), returned_result=record.get("returned_result"))
                db.add(row)
            else:
                row.agent_id = record["agent_id"]; row.task_id = record["task_id"]
                row.objective = record.get("objective", row.objective); row.task_card = record.get("task_card", row.task_card)
                row.status = record.get("status", row.status); row.returned_result = record.get("returned_result")
            db.commit()
        finally:
            db.close()

    def __contains__(self, ref):
        return self.get(ref) is not None
