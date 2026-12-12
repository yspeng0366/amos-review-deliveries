"""Task state machine — the single definition of legal lifecycle moves.

Vocabulary mirrors schemas/task-envelope.schema.json. `unknown` is the
outcome_unknown landing state: recoverable, never terminal, and the only
way out is verification (poll/collect), explicit failure, or cancel.
"""
from .models import TASK_STATUSES, TASK_TERMINAL

TRANSITIONS: dict[str, set[str]] = {
    "draft": {"validating", "planned", "queued", "cancelled"},
    "validating": {"planned", "approval_required", "failed", "cancelled"},
    "planned": {"queued", "approval_required", "cancelled"},
    "approval_required": {"queued", "cancelled", "failed"},
    "queued": {"dispatched", "cancelled", "failed"},
    "dispatched": {"running", "waiting_user", "waiting_external", "unknown", "failed", "cancelled", "timed_out"},
    "running": {"waiting_user", "waiting_external", "verifying", "succeeded", "partial",
                "failed", "cancelled", "timed_out", "unknown"},
    "waiting_user": {"running", "queued", "cancelled", "timed_out", "failed", "verifying", "unknown"},
    "waiting_external": {"running", "verifying", "failed", "cancelled", "timed_out", "unknown"},
    "verifying": {"succeeded", "partial", "failed", "unknown", "running"},
    "unknown": {"running", "verifying", "succeeded", "partial", "failed", "cancelled"},
    "succeeded": set(),
    "partial": set(),
    "failed": set(),
    "cancelled": set(),
    "timed_out": set(),
}

class IllegalTransition(Exception):
    pass

def can_transition(current: str, target: str) -> bool:
    if current == target:
        return True  # idempotent no-op (e.g. re-poll while running)
    return target in TRANSITIONS.get(current, set())

def assert_transition(current: str, target: str) -> None:
    if current not in TASK_STATUSES:
        raise IllegalTransition(f"unknown current task status: {current!r}")
    if target not in TASK_STATUSES:
        raise IllegalTransition(f"unknown target task status: {target!r}")
    if not can_transition(current, target):
        raise IllegalTransition(f"illegal task transition: {current} -> {target}")

def is_terminal(status: str) -> bool:
    return status in TASK_TERMINAL
