"""P0-C2 Revision 2 tests for review items C2-I1/I2/I3/I5/I6.

Real-HTTP tests run a uvicorn subprocess with shortened deadlines;
memory tests measure that server's peak RSS (VmHWM) delta.
"""
import hashlib, json, os, pathlib, socket, sqlite3, subprocess, sys, threading, time, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ["NO_PROXY"] = "127.0.0.1,localhost"  # local test server, no proxy
os.environ["no_proxy"] = "127.0.0.1,localhost"
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape as xml_escape
import httpx
import pytest
from fastapi.testclient import TestClient
from app.api import app
from app.db import SessionLocal
from app.models import Artifact, ArtifactReclaimOp, AuditOutbox
from app.storage import LocalStorage, MinioStorage, StorageEnumerationError
from app import p0c_artifacts

client = TestClient(app, raise_server_exceptions=False)
BOOT = {"x-bootstrap-token": "test-admin-token-not-a-real-secret"}
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 100
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

@pytest.fixture()
def env(tmp_path, monkeypatch):
    storage = LocalStorage(str(tmp_path / "store"))
    p0c_artifacts.set_storage_override(storage)
    monkeypatch.setenv("ARTIFACT_SPOOL_DIR", str(tmp_path / "spool"))
    admin = client.post("/admin/v1/bootstrap", headers=BOOT).json()["token"]
    def mk(typ):
        return client.post("/admin/v1/principals", json={"type": typ},
                           headers={"Authorization": f"Bearer {admin}"}).json()
    cg, m1 = mk("chatgpt"), mk("muse")
    H = lambda p: {"Authorization": f"Bearer {p['token']}"}
    yield {"admin": admin, "cg": cg, "m1": m1, "H": H, "storage": storage, "tmp": tmp_path}
    p0c_artifacts.set_storage_override(None)

def claimed(env):
    H = env["H"]; tt = "t-" + uuid.uuid4().hex[:8]
    tid = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": tt},
                      headers=H(env["cg"])).json()["task_id"]
    c = client.post("/muse/v1/tasks/claim", headers=H(env["m1"]), json={
        "supported_task_types": [tt], "claim_request_id": uuid.uuid4().hex}).json()["tasks"][0]
    client.post(f"/muse/v1/tasks/{tid}/ack", headers=H(env["m1"]),
                json={"lease_id": c["lease_id"], "fencing_token": c["fencing_token"]})
    return tid, c

def upload(env, tid, c, data=PNG, ct="image/png", name="a.png", idem=None):
    return client.post(f"/muse/v1/tasks/{tid}/artifacts",
                       files={"file": (name, data, ct)},
                       data={"lease_id": c["lease_id"],
                             "fencing_token": str(c["fencing_token"]),
                             "idempotency_key": idem or uuid.uuid4().hex,
                             "content_type": ct}, headers=env["H"](env["m1"]))

# ---------------- C2-I2: streaming JSON/text validation ----------------
def test_streaming_json_validator_matches_stdlib():
    cases = [b'{"a":1}', b'[1,2.5e+10,-0,0.5]', b'"hi\\u00e9\\n"', b'true',
             b'null', b'{"a":[{}]}', b' 123 ', '"中文"'.encode(), b'[]', b'{}',
             b'', b'{', b'{"a":}', b'[1,]', b'01', b'1.', b'1e', b'-', b'+1',
             b'.5', b"'x'", b'{"a":1} x', b'"bad\x01"', b'"\\x"', b'"\\u00g1"',
             b'tru', b'truex', b'[}', b'{"a" 1}', b'{a:1}', b'123abc',
             b'1e999', b'"unterminated', b'{"a":1,}', b'NaN', b'Infinity',
             b'[1 2]', b'{"a":1 "b":2}', b'"\xff"']
    for data in cases:
        try:
            json.loads(data.decode()); want = True
        except Exception:
            want = False
        if data in (b'NaN', b'Infinity'):
            want = False  # non-standard JSON: validator is stricter
        for cs in (1, 3, 1000):
            v = p0c_artifacts._JsonStreamValidator(); got = True
            try:
                for i in range(0, len(data), cs):
                    v.feed(data[i:i + cs])
                v.finish()
            except Exception:
                got = False
            assert got == want, (data, cs, want, got)

def test_check_content_streaming_boundaries(env, tmp_path):
    p = tmp_path / "t.txt"; p.write_bytes("héllo中文".encode() * 100)
    assert p0c_artifacts.check_content("text/plain", str(p), p.stat().st_size)
    p.write_bytes(b'{"k":"' + "中文".encode() * 100 + b'"}')
    assert p0c_artifacts.check_content("application/json", str(p), p.stat().st_size)
    p.write_bytes(b'{"k":"' + b"a" * 100000)  # unterminated big string
    with pytest.raises(Exception):
        p0c_artifacts.check_content("application/json", str(p), p.stat().st_size)

def test_legacy_put_get_zero_calls_all_mime(env):
    tid, c = claimed(env)
    calls = {"put": 0, "get": 0}
    orig_put, orig_get = env["storage"].put, env["storage"].get
    env["storage"].put = lambda *a: calls.__setitem__("put", calls["put"] + 1) or orig_put(*a)
    env["storage"].get = lambda *a: calls.__setitem__("get", calls["get"] + 1) or orig_get(*a)
    for data, ct in [(b'{"a":"' + b"x" * 100000 + b'"}', "application/json"),
                     ("héllo".encode() * 20000, "text/plain"), (PNG, "image/png")]:
        r = upload(env, tid, c, data=data, ct=ct, name="f.bin")
        assert r.status_code == 201, r.text
        d = client.get(f"/chatgpt/v1/artifacts/{r.json()['artifact_id']}/download",
                       headers=env["H"](env["cg"]))
        assert d.status_code == 200 and d.content == data
    assert calls == {"put": 0, "get": 0}

def test_process_budget_covers_audit_and_commit(env, monkeypatch):
    """Slow audit enqueue (pre-commit) -> 503, no row, bytes cleaned.
    Slow commit itself -> 503 but complete row; same-key retry 200."""
    tid, c = claimed(env)
    monkeypatch.setenv("ARTIFACT_PROCESS_BUDGET_S", "1")
    orig_enqueue = p0c_artifacts.enqueue
    def slow_enqueue(*a, **k):
        time.sleep(1.5); return orig_enqueue(*a, **k)
    monkeypatch.setattr(p0c_artifacts, "enqueue", slow_enqueue)
    idem = uuid.uuid4().hex
    r = upload(env, tid, c, idem=idem)
    assert r.status_code == 503, r.text
    db = SessionLocal(); assert db.query(Artifact).count() == 0; db.close()
    items, _ = env["storage"].list_keys(""); assert items == []
    monkeypatch.setattr(p0c_artifacts, "enqueue", orig_enqueue)
    from sqlalchemy.orm import Session as SASession
    orig_commit = SASession.commit
    slept = {"v": False}
    def slow_commit(self):
        if not slept["v"] and any(isinstance(o, Artifact)
                                  for o in self.identity_map.values()):
            slept["v"] = True; time.sleep(1.5)
        return orig_commit(self)
    monkeypatch.setattr(SASession, "commit", slow_commit)
    r = upload(env, tid, c, idem=idem)
    assert r.status_code == 503, r.text  # over budget, but commit landed
    monkeypatch.setattr(SASession, "commit", orig_commit)
    monkeypatch.setenv("ARTIFACT_PROCESS_BUDGET_S", "10")
    db = SessionLocal(); rows = db.query(Artifact).all(); db.close()
    assert len(rows) == 1  # complete, not half-visible
    assert env["storage"].exists(rows[0].storage_key)
    r2 = upload(env, tid, c, idem=idem)
    assert r2.status_code == 200 and r2.json()["artifact_id"] == rows[0].artifact_id

# ---------------- C2-I5/I6: MinIO XML entity + pagination fail-closed ----------------
class FakeMinio2:
    """S3-semantics fake with proper XML escaping + real pagination."""
    def __init__(self):
        self.objects = {}; self.uploads = {}; self.n = 0
        self.delete_calls = 0; self.abort_calls = 0
        def handler(req):
            from urllib.parse import urlparse, parse_qs, unquote
            u = urlparse(str(req.url))
            q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            key = unquote(u.path.split("/", 2)[2]) if u.path.count("/") >= 2 else ""
            if req.method == "POST" and "uploads" in q:
                self.n += 1; uid = f"up-{self.n}"
                self.uploads[uid] = {"key": key, "parts": {}}
                return httpx.Response(200, text="<InitiateMultipartUploadResult>"
                    f"<UploadId>{xml_escape(uid)}</UploadId></InitiateMultipartUploadResult>")
            if req.method == "PUT" and "partNumber" in q:
                self.uploads[q["uploadId"]]["parts"][int(q["partNumber"])] = req.content
                return httpx.Response(200, headers={"ETag": f'"{q["partNumber"]}"'})
            if req.method == "POST" and "uploadId" in q:
                up = self.uploads.pop(q["uploadId"])
                self.objects[up["key"]] = b"".join(up["parts"][i] for i in sorted(up["parts"]))
                return httpx.Response(200, text="<CompleteMultipartUploadResult/>")
            if req.method == "DELETE" and "uploadId" in q:
                self.abort_calls += 1
                if q["uploadId"] not in self.uploads:
                    return httpx.Response(404, text="<Error><Code>NoSuchUpload</Code></Error>")
                del self.uploads[q["uploadId"]]; return httpx.Response(204)
            if req.method == "DELETE":
                self.delete_calls += 1
                self.objects.pop(key, None); return httpx.Response(204)
            if req.method == "HEAD":
                if key not in self.objects: return httpx.Response(404)
                return httpx.Response(200, headers={"Content-Length": str(len(self.objects[key]))})
            if req.method == "GET" and "uploads" in q:
                items = sorted(self.uploads.items(), key=lambda kv: (kv[1]["key"], kv[0]))
                limit = int(q.get("max-uploads", "500")); start = 0
                if "upload-id-marker" in q:
                    start = [u2 for u2, _ in items].index(q["upload-id-marker"]) + 1
                page = items[start:start + limit]; trunc = start + limit < len(items)
                xml = "<ListMultipartUploadsResult>" + "".join(
                    f"<Upload><Key>{xml_escape(v['key'])}</Key><UploadId>{xml_escape(u2)}</UploadId>"
                    "<Initiated>2020-01-01T00:00:00Z</Initiated></Upload>" for u2, v in page)
                xml += f"<IsTruncated>{str(trunc).lower()}</IsTruncated>"
                if trunc:
                    xml += (f"<NextKeyMarker>{xml_escape(page[-1][1]['key'])}</NextKeyMarker>"
                            f"<NextUploadIdMarker>{xml_escape(page[-1][0])}</NextUploadIdMarker>")
                return httpx.Response(200, text=xml + "</ListMultipartUploadsResult>")
            if req.method == "GET" and q.get("list-type") == "2":
                keys = sorted(self.objects)
                limit = int(q.get("max-keys", "500")); start = 0
                if "continuation-token" in q:
                    start = keys.index(q["continuation-token"]) + 1
                page = keys[start:start + limit]; trunc = start + limit < len(keys)
                xml = "<ListBucketResult>" + "".join(
                    f"<Contents><Key>{xml_escape(k)}</Key><Size>{len(self.objects[k])}</Size>"
                    "<LastModified>2020-01-01T00:00:00Z</LastModified></Contents>" for k in page)
                xml += f"<KeyCount>{len(page)}</KeyCount>"
                xml += f"<IsTruncated>{str(trunc).lower()}</IsTruncated>"
                if trunc:
                    xml += f"<NextContinuationToken>{xml_escape(page[-1])}</NextContinuationToken>"
                return httpx.Response(200, text=xml + "</ListBucketResult>")
            if req.method == "GET":
                if key not in self.objects: return httpx.Response(404)
                return httpx.Response(200, content=self.objects[key])
            return httpx.Response(400, text="bad")
        self.transport = httpx.MockTransport(handler)
    def storage(self):
        return MinioStorage("http://minio.test", "bucket", "ak", "sk",
                            transport=self.transport)

def test_minio_entity_unicode_referenced_not_candidate(env):
    from app.reclaim import run_reclaim
    fake = FakeMinio2(); st = fake.storage()
    ref_key = "aid1/a&b<c>d中文.png"
    orphan_keys = ["aid2/x&y<z>.png", "aid3/普通文件.png"]
    for k in [ref_key] + orphan_keys:
        fake.objects[k] = b"data"
    for i in range(3):
        fake.uploads[f"up-x{i}"] = {"key": f"mp{i}/f&<.bin", "parts": {}}
    db = SessionLocal()
    db.add(Artifact(artifact_id="aid1", filename="a&b<c>d中文.png",
                    storage_key=ref_key, storage_backend="minio"))
    db.commit()
    seen, cursor = [], None
    while True:
        page, cursor = st.list_keys("", cursor, 2)
        seen += [i["key"] for i in page]
        if not cursor: break
    assert sorted(seen) == sorted([ref_key] + orphan_keys), seen
    rep = run_reclaim(db, st, min_age_seconds=3600, page_limit=2)
    assert rep["objects_seen"] == 3 and rep["multipart_seen"] == 3, rep
    assert rep["deleted"] == 2 and rep["aborted"] == 3, rep
    assert ref_key in fake.objects
    assert all(k not in fake.objects for k in orphan_keys)
    assert fake.uploads == {}
    db.close()

def _canned_storage(objects_xml, multipart_xml):
    def handler(req):
        from urllib.parse import urlparse, parse_qs
        q = {k: v[0] for k, v in parse_qs(urlparse(str(req.url)).query,
                                          keep_blank_values=True).items()}
        return httpx.Response(200, text=multipart_xml if "uploads" in q else objects_xml)
    return MinioStorage("http://minio.test", "bucket", "ak", "sk",
                        transport=httpx.MockTransport(handler))

GOOD_OBJ = ("<ListBucketResult><Contents><Key>orphan/f</Key><Size>1</Size>"
            "<LastModified>2020-01-01T00:00:00Z</LastModified></Contents>"
            "<KeyCount>1</KeyCount><IsTruncated>false</IsTruncated></ListBucketResult>")
GOOD_MP = "<ListMultipartUploadsResult><IsTruncated>false</IsTruncated></ListMultipartUploadsResult>"
BAD_OBJECT_XML = {
    "missing_marker": "<ListBucketResult><IsTruncated>true</IsTruncated></ListBucketResult>",
    "empty_marker": "<ListBucketResult><IsTruncated>true</IsTruncated>"
                    "<NextContinuationToken></NextContinuationToken></ListBucketResult>",
    "missing_istruncated": "<ListBucketResult></ListBucketResult>",
    "invalid_istruncated": "<ListBucketResult><IsTruncated>yes</IsTruncated></ListBucketResult>",
    "duplicate_istruncated": "<ListBucketResult><IsTruncated>false</IsTruncated>"
                             "<IsTruncated>false</IsTruncated></ListBucketResult>",
    "bad_xml": "<ListBucketResult><Contents>",
    "keycount_mismatch": "<ListBucketResult><Contents><Key>a</Key><Size>1</Size>"
                         "<LastModified>2020-01-01T00:00:00Z</LastModified></Contents>"
                         "<KeyCount>2</KeyCount><IsTruncated>false</IsTruncated></ListBucketResult>",
    "contents_missing_key": "<ListBucketResult><Contents><Size>1</Size>"
                            "<LastModified>2020-01-01T00:00:00Z</LastModified></Contents>"
                            "<IsTruncated>false</IsTruncated></ListBucketResult>",
    "error_document": "<Error><Code>SlowDown</Code></Error>",
}
BAD_MP_XML = {
    "missing_markers": "<ListMultipartUploadsResult><IsTruncated>true</IsTruncated></ListMultipartUploadsResult>",
    "missing_upload_marker": "<ListMultipartUploadsResult><IsTruncated>true</IsTruncated>"
                             "<NextKeyMarker>k</NextKeyMarker></ListMultipartUploadsResult>",
    "missing_istruncated": "<ListMultipartUploadsResult></ListMultipartUploadsResult>",
    "invalid_istruncated": "<ListMultipartUploadsResult><IsTruncated>1</IsTruncated></ListMultipartUploadsResult>",
    "duplicate_istruncated": "<ListMultipartUploadsResult><IsTruncated>false</IsTruncated>"
                             "<IsTruncated>true</IsTruncated></ListMultipartUploadsResult>",
    "bad_xml": "not xml at all",
    "upload_missing_id": "<ListMultipartUploadsResult><Upload><Key>k</Key>"
                         "<Initiated>2020-01-01T00:00:00Z</Initiated></Upload>"
                         "<IsTruncated>false</IsTruncated></ListMultipartUploadsResult>",
}

@pytest.mark.parametrize("name", sorted(BAD_OBJECT_XML))
def test_minio_object_enum_fail_closed(env, name):
    from app.reclaim import run_reclaim
    st = _canned_storage(BAD_OBJECT_XML[name], GOOD_MP)
    with pytest.raises(StorageEnumerationError):
        st.list_keys("", None, 2)
    calls = {"delete": 0, "abort": 0}
    st.delete = lambda k: calls.__setitem__("delete", calls["delete"] + 1)
    st.abort_multipart = lambda k, u: calls.__setitem__("abort", calls["abort"] + 1)
    db = SessionLocal()
    rep = run_reclaim(db, st, min_age_seconds=0)
    assert rep["incomplete"] is True and rep["deleted"] == 0 and rep["aborted"] == 0, rep
    assert calls == {"delete": 0, "abort": 0}
    db.close()

@pytest.mark.parametrize("name", sorted(BAD_MP_XML))
def test_minio_multipart_enum_fail_closed(env, name):
    from app.reclaim import run_reclaim
    st = _canned_storage(GOOD_OBJ, BAD_MP_XML[name])
    with pytest.raises(StorageEnumerationError):
        st.list_incomplete_multipart("", None, 2)
    calls = {"delete": 0, "abort": 0}
    st.delete = lambda k: calls.__setitem__("delete", calls["delete"] + 1)
    st.abort_multipart = lambda k, u: calls.__setitem__("abort", calls["abort"] + 1)
    db = SessionLocal()
    rep = run_reclaim(db, st, min_age_seconds=0)
    assert rep["incomplete"] is True and rep["deleted"] == 0 and rep["aborted"] == 0, rep
    assert calls == {"delete": 0, "abort": 0}
    db.close()

def test_minio_nonadvancing_marker_rejected(env):
    pages = [
        "<ListBucketResult><Contents><Key>a</Key><Size>1</Size>"
        "<LastModified>2020-01-01T00:00:00Z</LastModified></Contents>"
        "<IsTruncated>true</IsTruncated><NextContinuationToken>tok1</NextContinuationToken></ListBucketResult>",
        "<ListBucketResult><Contents><Key>b</Key><Size>1</Size>"
        "<LastModified>2020-01-01T00:00:00Z</LastModified></Contents>"
        "<IsTruncated>true</IsTruncated><NextContinuationToken>tok1</NextContinuationToken></ListBucketResult>",
    ]
    mp_pages = [
        "<ListMultipartUploadsResult><Upload><Key>a</Key><UploadId>u1</UploadId>"
        "<Initiated>2020-01-01T00:00:00Z</Initiated></Upload><IsTruncated>true</IsTruncated>"
        "<NextKeyMarker>a</NextKeyMarker><NextUploadIdMarker>u1</NextUploadIdMarker></ListMultipartUploadsResult>",
        "<ListMultipartUploadsResult><Upload><Key>b</Key><UploadId>u2</UploadId>"
        "<Initiated>2020-01-01T00:00:00Z</Initiated></Upload><IsTruncated>true</IsTruncated>"
        "<NextKeyMarker>a</NextKeyMarker><NextUploadIdMarker>u1</NextUploadIdMarker></ListMultipartUploadsResult>",
    ]
    def handler(req):
        from urllib.parse import urlparse, parse_qs
        q = {k: v[0] for k, v in parse_qs(urlparse(str(req.url)).query,
                                          keep_blank_values=True).items()}
        if "uploads" in q:
            return httpx.Response(200, text=mp_pages[1] if "upload-id-marker" in q else mp_pages[0])
        return httpx.Response(200, text=pages[1] if "continuation-token" in q else pages[0])
    st = MinioStorage("http://minio.test", "bucket", "ak", "sk",
                      transport=httpx.MockTransport(handler))
    page, cursor = st.list_keys("", None, 1); assert cursor == "tok1"
    with pytest.raises(StorageEnumerationError):
        st.list_keys("", cursor, 1)
    page, cursor = st.list_incomplete_multipart("", None, 1)
    with pytest.raises(StorageEnumerationError):
        st.list_incomplete_multipart("", cursor, 1)

# ---------------- C2-I3: reclaim external-op claim gate ----------------
class CountingLocal(LocalStorage):
    _transport = object()
    def __init__(self, root):
        super().__init__(root); self.delete_calls = []
    def delete(self, key):
        self.delete_calls.append(key); super().delete(key)

def _orphan_setup(env):
    st = CountingLocal(str(env["tmp"] / "gate-store"))
    st.put("orphan-old/file.bin", b"orphan")
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    p = st._path("orphan-old/file.bin"); os.utime(p, (old.timestamp(), old.timestamp()))
    return st

def _set_expiry(op_id, when):
    s = SessionLocal()
    op = s.get(ArtifactReclaimOp, op_id); op.claim_expires_at = when
    s.commit(); s.close()

def test_reclaim_gate_expired_claim_never_starts_external(env):
    from app.reclaim import run_reclaim
    st = _orphan_setup(env); db = SessionLocal()
    def expire(op_id, worker, gen):
        _set_expiry(op_id, datetime.now(timezone.utc) - timedelta(seconds=5))
    rep = run_reclaim(db, st, min_age_seconds=3600, worker="workerA",
                      before_external_hook=expire)
    assert st.delete_calls == [] and rep["deleted"] == 0, rep
    assert rep.get("skipped_lost_claim") == 1
    assert st.exists("orphan-old/file.bin")
    rep2 = run_reclaim(db, st, min_age_seconds=3600, worker="workerB")
    assert rep2["deleted"] == 1 and not st.exists("orphan-old/file.bin"), rep2
    db.expire_all()
    audits = [o for o in db.query(AuditOutbox).all()
              if (o.payload or {}).get("action") == "artifact.orphan_reclaim.completed"]
    assert len(audits) == 1
    op = db.query(ArtifactReclaimOp).one()
    assert op.claimed_by == "workerB" and op.claim_generation == 2
    db.close()

def test_reclaim_gate_b_takeover_before_a_resumes(env):
    from app.reclaim import run_reclaim, claim_op, settle_op
    st = _orphan_setup(env); db = SessionLocal()
    def takeover(op_id, worker, gen):
        _set_expiry(op_id, datetime.now(timezone.utc) - timedelta(seconds=5))
        s = SessionLocal()
        assert claim_op(s, op_id, "workerB", lease_seconds=60) == gen + 1
        s.close()
    rep = run_reclaim(db, st, min_age_seconds=3600, worker="workerA",
                      before_external_hook=takeover)
    assert st.delete_calls == [] and rep["deleted"] == 0, rep
    assert st.exists("orphan-old/file.bin")
    op = db.query(ArtifactReclaimOp).one(); db.rollback()
    st.delete(op.storage_key)
    assert settle_op(db, op.op_id, "workerA", 1, "completed") == 0
    assert settle_op(db, op.op_id, "workerB", 2, "completed") == 1
    db.expire_all()
    audits = [o for o in db.query(AuditOutbox).all()
              if (o.payload or {}).get("action") == "artifact.orphan_reclaim.completed"]
    assert len(audits) == 1
    db.close()

def test_reclaim_gate_short_remaining_renews_then_executes(env):
    from app.reclaim import run_reclaim
    st = _orphan_setup(env); db = SessionLocal()
    def shrink(op_id, worker, gen):
        _set_expiry(op_id, datetime.now(timezone.utc) + timedelta(seconds=10))
    rep = run_reclaim(db, st, min_age_seconds=3600, worker="workerA",
                      before_external_hook=shrink)
    assert rep["deleted"] == 1 and len(st.delete_calls) == 1, rep
    db.close()

def test_reclaim_heartbeat_loss_propagates_to_main(env):
    from app.reclaim import run_reclaim
    st = _orphan_setup(env); db = SessionLocal()
    def expire_and_wait(op_id, worker, gen):
        _set_expiry(op_id, datetime.now(timezone.utc) - timedelta(seconds=5))
        time.sleep(0.7)
    rep = run_reclaim(db, st, min_age_seconds=3600, worker="workerA",
                      heartbeat_seconds=0.2, before_external_hook=expire_and_wait)
    assert st.delete_calls == [] and rep["deleted"] == 0, rep
    assert st.exists("orphan-old/file.bin")
    db.close()

def test_verify_claim_for_external_unit(env):
    from app.reclaim import claim_op, verify_claim_for_external
    db = SessionLocal()
    op = ArtifactReclaimOp(op_type="object_delete", storage_key="x/y", status="pending")
    db.add(op); db.commit(); op_id = op.op_id
    gen = claim_op(db, op_id, "workerA", lease_seconds=60)
    assert verify_claim_for_external(db, op_id, "workerA", gen, 25, 60) is True
    assert verify_claim_for_external(db, op_id, "workerB", gen, 25, 60) is False
    assert verify_claim_for_external(db, op_id, "workerA", gen + 1, 25, 60) is False
    _set_expiry(op_id, datetime.now(timezone.utc) - timedelta(seconds=1))
    assert verify_claim_for_external(db, op_id, "workerA", gen, 25, 60) is False
    db.close()

# ---------------- C2-I1/I2: real HTTP server (uvicorn subprocess) ----------------
class Server:
    def __init__(self, tmp, extra_env=None):
        tmp.mkdir(parents=True, exist_ok=True)
        self.dir = tmp; self.spool = tmp / "spool"; self.store = tmp / "store"
        self.dbfile = tmp / "db.sqlite"
        sock = socket.socket(); sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]; sock.close()
        env = {**os.environ,
               "DATABASE_URL": f"sqlite:///{self.dbfile}",
               "ADMIN_BOOTSTRAP_TOKEN": "test-admin-token-not-a-real-secret",
               "AMOS_PEPPER_V1": "test-pepper-not-a-real-secret",
               "AMOS_ARTIFACT_DIR": str(self.store),
               "ARTIFACT_SPOOL_DIR": str(self.spool),
               "PYTHONPATH": ROOT, "LONG_POLL_GLOBAL_MAX": "4", "DB_POOL_SIZE": "20", **(extra_env or {})}
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.api:app",
             "--host", "127.0.0.1", "--port", str(self.port), "--log-level", "warning"],
            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.base = f"http://127.0.0.1:{self.port}"
        for _ in range(100):
            try:
                if httpx.get(self.base + "/health", timeout=2).status_code == 200:
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server did not start")
        self.admin = httpx.post(self.base + "/admin/v1/bootstrap", headers=BOOT).json()["token"]
    def principal(self, typ):
        return httpx.post(self.base + "/admin/v1/principals", json={"type": typ},
                          headers={"Authorization": f"Bearer {self.admin}"}).json()
    def claimed(self, cg, m1):
        tt = "t-" + uuid.uuid4().hex[:8]
        H = lambda p: {"Authorization": f"Bearer {p['token']}"}
        tid = httpx.post(self.base + "/chatgpt/v1/tasks",
                         json={"objective": "o", "task_type": tt}, headers=H(cg)).json()["task_id"]
        c = httpx.post(self.base + "/muse/v1/tasks/claim", headers=H(m1), json={
            "supported_task_types": [tt], "claim_request_id": uuid.uuid4().hex}).json()["tasks"][0]
        httpx.post(f"{self.base}/muse/v1/tasks/{tid}/ack", headers=H(m1),
                   json={"lease_id": c["lease_id"], "fencing_token": c["fencing_token"]})
        return tid, c
    def upload(self, tid, c, m1, data=PNG, ct="image/png", name="a.png", idem=None):
        return httpx.post(f"{self.base}/muse/v1/tasks/{tid}/artifacts",
                          files={"file": (name, data, ct)},
                          data={"lease_id": c["lease_id"],
                                "fencing_token": str(c["fencing_token"]),
                                "idempotency_key": idem or uuid.uuid4().hex,
                                "content_type": ct},
                          headers={"Authorization": f"Bearer {m1['token']}"}, timeout=60)
    def spool_files(self):
        return os.listdir(self.spool) if self.spool.exists() else []
    def store_files(self):
        out = []
        for root, _, files in os.walk(self.store):
            out += [os.path.join(root, f) for f in files]
        return out
    def artifact_rows(self):
        con = sqlite3.connect(self.dbfile)
        try:
            return con.execute("SELECT count(*) FROM artifacts").fetchone()[0]
        finally:
            con.close()
    def hwm_kb(self):
        for line in open(f"/proc/{self.proc.pid}/status"):
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    def stop(self):
        self.proc.terminate()
        try: self.proc.wait(timeout=10)
        except Exception: self.proc.kill()

def _multipart_head(tid, token, boundary, total_len):
    return (f"POST /muse/v1/tasks/{tid}/artifacts HTTP/1.1\r\nHost: x\r\n"
            f"Authorization: Bearer {token}\r\n"
            f"Content-Type: multipart/form-data; boundary={boundary}\r\n"
            f"Content-Length: {total_len}\r\nConnection: close\r\n\r\n").encode()

def _multipart_body(c, boundary, file_bytes):
    parts = []
    for name, val in [("lease_id", c["lease_id"]),
                      ("fencing_token", str(c["fencing_token"])),
                      ("idempotency_key", uuid.uuid4().hex),
                      ("content_type", "image/png")]:
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                     f'name="{name}"\r\n\r\n{val}\r\n'.encode())
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                 f'name="file"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n'.encode())
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts)

def _read_all(sock, timeout=10):
    sock.settimeout(timeout); data = b""
    try:
        while True:
            chunk = sock.recv(65536)
            if not chunk: break
            data += chunk
    except (socket.timeout, ConnectionResetError):
        pass
    return data

def _wait_spool_empty(srv, timeout=6):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if srv.spool_files() == []:
            return True
        time.sleep(0.2)
    return srv.spool_files() == []

@pytest.fixture()
def http_server(tmp_path):
    srv = Server(tmp_path, {"ARTIFACT_RECEIVE_DEADLINE_S": "3",
                            "ARTIFACT_IDLE_TIMEOUT_S": "1",
                            "ARTIFACT_TOTAL_DEADLINE_S": "6",
                            "ARTIFACT_PROCESS_BUDGET_S": "5",
                            "ARTIFACT_SEND_DEADLINE_S": "2"})
    yield srv
    srv.stop()

def test_http_idle_and_slow_drip_and_disconnect_cleanup(http_server):
    srv = http_server
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    boundary = "----rev2boundary"
    body = _multipart_body(c, boundary, PNG + b"y" * 200000)
    s = socket.create_connection(("127.0.0.1", srv.port))
    s.sendall(_multipart_head(tid, m1["token"], boundary, len(body)) + body[:1000])
    resp = _read_all(s, timeout=8); s.close()
    assert b" 408" in resp.split(b"\r\n")[0], resp[:200]
    assert _wait_spool_empty(srv) and srv.artifact_rows() == 0 and srv.store_files() == []
    s = socket.create_connection(("127.0.0.1", srv.port))
    s.sendall(_multipart_head(tid, m1["token"], boundary, len(body)))
    sent = 0; t0 = time.time()
    try:
        while sent < len(body) and time.time() - t0 < 8:
            s.sendall(body[sent:sent + 2000]); sent += 2000; time.sleep(0.4)
    except (BrokenPipeError, ConnectionResetError):
        pass
    resp = _read_all(s, timeout=8); s.close()
    assert b" 408" in resp.split(b"\r\n")[0], resp[:200]
    assert _wait_spool_empty(srv) and srv.artifact_rows() == 0 and srv.store_files() == []
    s = socket.create_connection(("127.0.0.1", srv.port))
    s.sendall(_multipart_head(tid, m1["token"], boundary, len(body)) + body[:5000])
    s.close(); time.sleep(1.5)
    assert _wait_spool_empty(srv) and srv.artifact_rows() == 0 and srv.store_files() == []
    r = srv.upload(tid, c, m1)
    assert r.status_code == 201, r.text

def test_http_total_deadline_cleanup(tmp_path):
    srv = Server(tmp_path, {"ARTIFACT_RECEIVE_DEADLINE_S": "30",
                            "ARTIFACT_IDLE_TIMEOUT_S": "10",
                            "ARTIFACT_TOTAL_DEADLINE_S": "3",
                            "ARTIFACT_PROCESS_BUDGET_S": "10"})
    try:
        cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
        tid, c = srv.claimed(cg, m1)
        boundary = "----rev2boundary"
        body = _multipart_body(c, boundary, PNG + b"y" * 200000)
        s = socket.create_connection(("127.0.0.1", srv.port))
        s.sendall(_multipart_head(tid, m1["token"], boundary, len(body)))
        sent = 0; t0 = time.time()
        try:
            while sent < len(body) and time.time() - t0 < 8:
                s.sendall(body[sent:sent + 2000]); sent += 2000; time.sleep(0.4)
        except (BrokenPipeError, ConnectionResetError):
            pass
        resp = _read_all(s, timeout=8); s.close()
        assert b" 408" in resp.split(b"\r\n")[0], resp[:200]
        assert _wait_spool_empty(srv) and srv.artifact_rows() == 0
        assert srv.store_files() == []
    finally:
        srv.stop()

def test_http_processing_timeout_cleanup(tmp_path):
    srv = Server(tmp_path, {"ARTIFACT_PROCESS_BUDGET_S": "1",
                            "AMOS_TEST_PROCESS_DELAY_S": "2.5"})
    try:
        cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
        tid, c = srv.claimed(cg, m1)
        r = srv.upload(tid, c, m1)
        assert r.status_code == 503, r.text
        assert "process_budget_exceeded" in r.text
        assert _wait_spool_empty(srv) and srv.artifact_rows() == 0
        assert srv.store_files() == []
    finally:
        srv.stop()

def test_http_download_send_timeout_and_disconnect_cleanup(http_server):
    srv = http_server
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    big = b"\x89PNG\r\n\x1a\n" + b"y" * (30 * 1024 * 1024)
    r = srv.upload(tid, c, m1, data=big)
    assert r.status_code == 201, r.text[:200]
    aid = r.json()["artifact_id"]
    def raw_download():
        s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
        s.connect(("127.0.0.1", srv.port))
        s.sendall(f"GET /chatgpt/v1/artifacts/{aid}/download HTTP/1.1\r\nHost: x\r\n"
                  f"Authorization: Bearer {cg['token']}\r\nConnection: close\r\n\r\n".encode())
        return s
    s = raw_download(); first = s.recv(65536); assert b" 200" in first.split(b"\r\n")[0]
    time.sleep(4)
    rest = _read_all(s, timeout=8); s.close()
    received = len(first) + len(rest)
    assert received < len(big), f"download completed despite stall: {received}"
    assert _wait_spool_empty(srv)
    s = raw_download(); s.recv(65536); s.close()
    assert _wait_spool_empty(srv)
    assert srv.artifact_rows() == 1
    d = httpx.get(f"{srv.base}/chatgpt/v1/artifacts/{aid}/download",
                  headers={"Authorization": f"Bearer {cg['token']}"}, timeout=60)
    assert d.status_code == 200 and len(d.content) == len(big)
    assert _wait_spool_empty(srv)

def _write_big(path, kind):
    target = 50 * 1024 * 1024
    with open(path, "wb") as f:
        if kind == "json":
            f.write(b'{"data":"'); remain = target - 11
            while remain > 0:
                chunk = b"a" * min(remain, 1 << 20); f.write(chunk); remain -= len(chunk)
            f.write(b'"}')
        elif kind == "text":
            f.write("héllo中文\n".encode()); remain = target - f.tell()
            while remain > 0:
                chunk = b"a" * min(remain, 1 << 20); f.write(chunk); remain -= len(chunk)
        else:
            f.write(b"\x89PNG\r\n\x1a\n"); remain = target - 8
            while remain > 0:
                chunk = b"y" * min(remain, 1 << 20); f.write(chunk); remain -= len(chunk)
    assert os.path.getsize(path) == target

def _stream_upload(srv, tid, c, m1, path, ct):
    boundary = "----rev2memboundary"
    head = b""
    for name, val in [("lease_id", c["lease_id"]),
                      ("fencing_token", str(c["fencing_token"])),
                      ("idempotency_key", uuid.uuid4().hex),
                      ("content_type", ct)]:
        head += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f'name="{name}"\r\n\r\n{val}\r\n').encode()
    head += (f"--{boundary}\r\nContent-Disposition: form-data; "
             f'name="file"; filename="big.bin"\r\nContent-Type: {ct}\r\n\r\n').encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    def gen():
        yield head
        with open(path, "rb") as f:
            while True:
                chunk = f.read(262144)
                if not chunk: break
                yield chunk
        yield tail
    return httpx.post(f"{srv.base}/muse/v1/tasks/{tid}/artifacts", content=gen(),
                      headers={"Authorization": f"Bearer {m1['token']}",
                               "Content-Type": f"multipart/form-data; boundary={boundary}"},
                      timeout=120)

def test_http_memory_bound_50mb_and_concurrent(tmp_path):
    # 7x50MB stored + 3x50MB fixtures exceed the 512MB /tmp tmpfs:
    # keep this test's files on the workspace filesystem (data/ ignored)
    import shutil
    base = os.path.join(ROOT, "data", f"rev2-mem-{uuid.uuid4().hex[:8]}")
    os.makedirs(base)
    tmp_path = pathlib.Path(base)
    srv = Server(tmp_path / "srv")
    try:
        cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
        tid, c = srv.claimed(cg, m1)
        assert srv.upload(tid, c, m1).status_code == 201
        files = {}
        for kind, ct in [("json", "application/json"), ("text", "text/plain"),
                         ("png", "image/png")]:
            p = tmp_path / f"big-{kind}.bin"; _write_big(p, kind); files[kind] = (p, ct)
        for kind in ("json", "text", "png"):
            p, ct = files[kind]
            before = srv.hwm_kb()
            r = _stream_upload(srv, tid, c, m1, p, ct)
            assert r.status_code == 201, (kind, r.text[:200])
            delta_mb = (srv.hwm_kb() - before) / 1024
            print(f"50MB {kind} upload server VmHWM delta={delta_mb:.1f}MB")
            assert delta_mb < 16, (kind, delta_mb)
        jobs = []
        for _ in range(4):
            m = srv.principal("muse"); t2, c2 = srv.claimed(cg, m)
            jobs.append((t2, c2, m))
        before = srv.hwm_kb(); results = []
        def work(t2, c2, m):
            results.append(_stream_upload(srv, t2, c2, m, files["json"][0],
                                          "application/json").status_code)
        threads = [threading.Thread(target=work, args=j) for j in jobs]
        for t in threads: t.start()
        for t in threads: t.join(timeout=180)
        assert sorted(results) == [201, 201, 201, 201], results
        delta_mb = (srv.hwm_kb() - before) / 1024
        print(f"4x50MB concurrent JSON server VmHWM delta={delta_mb:.1f}MB")
        assert delta_mb < 64, delta_mb
        assert _wait_spool_empty(srv)
    finally:
        srv.stop()
        shutil.rmtree(base, ignore_errors=True)
