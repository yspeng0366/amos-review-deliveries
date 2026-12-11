"""Task queue — wake-up/delivery only, never the source of truth.

PostgreSQL holds task state; the queue only tells workers "this task id
needs attention". Two backends behind one interface:
- InMemoryQueue: tests and single-process dev.
- RedisStreamsQueue: production. Written against the minimal redis-py
  client surface (xadd / xreadgroup / xack) so it can be unit-tested
  with a fake client; consumer groups give at-least-once delivery, and
  the worker's lease+fencing in the database is what makes redelivery
  safe.
"""
import time
import uuid

STREAM = "amos:tasks"
GROUP = "amos-workers"

class InMemoryQueue:
    name = "memory"
    def __init__(self, reschedule_delay: float = 0.5):
        self._items: list[tuple[float, int, str]] = []  # (available_at, seq, task_id)
        self._seq = 0
        # Delay before a rescheduled (still-running) task becomes
        # available again — the anti-hot-loop / anti-polling-storm
        # backoff for the in-memory backend (R2).
        self.reschedule_delay = reschedule_delay

    def enqueue(self, task_id: str, delay_seconds: float = 0.0) -> None:
        self._seq += 1
        self._items.append((time.monotonic() + delay_seconds, self._seq, task_id))

    def reschedule(self, task_id: str) -> None:
        """Re-deliver an unfinished task after the backoff delay. This
        is the InMemory counterpart of Redis pending/claim recovery."""
        self.enqueue(task_id, delay_seconds=self.reschedule_delay)

    def dequeue(self, timeout: float = 0.0) -> str | None:
        now = time.monotonic()
        ready = [it for it in self._items if it[0] <= now]
        if ready:
            item = min(ready)
            self._items.remove(item)
            return item[2]
        if timeout:
            time.sleep(min(timeout, 0.05))
        return None

    def ack(self, task_id: str) -> None:
        pass  # nothing to acknowledge in-process

    def __len__(self) -> int:
        return len(self._items)

class RedisStreamsQueue:
    name = "redis"
    def __init__(self, client, consumer: str | None = None, stream: str = STREAM, group: str = GROUP):
        self.client = client
        self.stream = stream
        self.group = group
        self.consumer = consumer or f"worker-{uuid.uuid4().hex[:8]}"
        self._pending: dict[str, str] = {}  # stream entry id -> task_id
        try:
            self.client.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except Exception:
            pass  # group already exists

    def enqueue(self, task_id: str) -> None:
        self.client.xadd(self.stream, {"task_id": task_id})

    def dequeue(self, timeout: float = 5.0) -> str | None:
        resp = self.client.xreadgroup(self.group, self.consumer,
                                      {self.stream: ">"}, count=1, block=int(timeout * 1000))
        if not resp:
            return None
        for _stream, entries in resp:
            for entry_id, fields in entries:
                task_id = fields.get("task_id") or fields.get(b"task_id")
                if isinstance(task_id, bytes):
                    task_id = task_id.decode()
                self._pending[entry_id] = task_id
                return task_id
        return None

    def reschedule(self, task_id: str) -> None:
        """No-op BY DESIGN: an un-acked Redis Streams entry stays in
        the consumer group's pending list and is redelivered through
        claim_pending — that IS the rescheduling mechanism. Adding a
        fresh stream entry here would duplicate delivery."""

    def ack(self, task_id: str) -> None:
        for entry_id, tid in list(self._pending.items()):
            if tid == task_id:
                self.client.xack(self.stream, self.group, entry_id)
                del self._pending[entry_id]
                return

    def claim_pending(self, min_idle_ms: int = 60000, count: int = 10) -> list[str]:
        """Recover messages whose consumer died before ack (issue 7).
        Returns the task ids re-claimed by THIS consumer."""
        out: list[str] = []
        try:
            pending = self.client.xpending_range(self.stream, self.group,
                                                 min="-", max="+", count=count)
        except Exception:
            return out
        for entry in pending or []:
            if entry.get("time_since_delivered", 0) < min_idle_ms:
                continue
            try:
                claimed = self.client.xclaim(self.stream, self.group, self.consumer,
                                             min_idle_time=min_idle_ms,
                                             message_ids=[entry["message_id"]])
            except Exception:
                continue
            for entry_id, fields in claimed or []:
                task_id = fields.get("task_id") or fields.get(b"task_id")
                if isinstance(task_id, bytes):
                    task_id = task_id.decode()
                self._pending[entry_id] = task_id
                out.append(task_id)
        return out

_queue_singleton = None

def get_queue():
    """Process-wide queue accessor used by API/coordinator wiring."""
    global _queue_singleton
    if _queue_singleton is None:
        _queue_singleton = queue_from_env()
    return _queue_singleton

def queue_from_env():
    import os
    url = os.environ.get("REDIS_URL")
    if not url:
        return InMemoryQueue()
    import redis  # redis-py, in requirements; imported lazily so tests need no server
    return RedisStreamsQueue(redis.Redis.from_url(url, decode_responses=True))
