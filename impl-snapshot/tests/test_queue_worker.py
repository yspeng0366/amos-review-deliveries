"""Queue & worker tests: in-memory queue, Redis Streams against a fake
client (no server), and the worker driving a task end-to-end."""
import pytest
from app.adapters.mock_api import MockAPIAdapter
from app.queue import InMemoryQueue, RedisStreamsQueue
from app.tasks import TaskService
from app.worker import process_task

def test_inmemory_queue_roundtrip():
    q = InMemoryQueue()
    assert q.dequeue() is None
    q.enqueue("t-1"); q.enqueue("t-2")
    assert q.dequeue() == "t-1"
    q.ack("t-1")
    assert q.dequeue() == "t-2"

class FakeRedis:
    def __init__(self):
        self.stream = []  # (entry_id, fields)
        self.acked = []
        self._n = 0
    def xgroup_create(self, stream, group, id="0", mkstream=True):
        return True
    def xadd(self, stream, fields):
        self._n += 1
        entry = f"{self._n}-0"
        self.stream.append((entry, dict(fields)))
        return entry
    def xreadgroup(self, group, consumer, streams, count=1, block=0):
        if not self.stream:
            return None
        entry, fields = self.stream.pop(0)
        return [("amos:tasks", [(entry, fields)])]
    def xack(self, stream, group, entry_id):
        self.acked.append(entry_id)
        return 1

def test_redis_streams_queue_with_fake_client():
    fake = FakeRedis()
    q = RedisStreamsQueue(fake, consumer="w1")
    q.enqueue("task-9")
    assert q.dequeue(timeout=0.1) == "task-9"
    q.ack("task-9")
    assert fake.acked == ["1-0"]
    assert q.dequeue(timeout=0.1) is None

def test_worker_processes_task_to_success(db):
    shared = MockAPIAdapter("mock-agent")
    svc = TaskService(db, adapter_factory=lambda aid: shared)
    t = svc.create("worker job", agent_id="mock-agent")
    status = process_task(db, t.task_id, "worker-test", adapter_factory=lambda aid: shared)
    assert status == "succeeded"
    assert svc.get(t.task_id).result["summary"].startswith("Mock result")

def test_worker_missing_task(db):
    assert process_task(db, "no-such-task", "worker-test") == "missing"
