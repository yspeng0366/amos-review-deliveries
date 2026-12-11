"""P0-C2 SQLite matrix (scheme §8.1-8.8, 7b/7c local parts)."""
import hashlib, os, tracemalloc, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from app.api import app
from app.db import SessionLocal
from app.models import Task, Artifact, ArtifactReclaimOp, AuditOutbox
from app.storage import LocalStorage
from app import p0c_artifacts

client = TestClient(app, raise_server_exceptions=False)
BOOT = {"x-bootstrap-token": "test-admin-token-not-a-real-secret"}
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 100

@pytest.fixture()
def env(tmp_path, monkeypatch):
    storage = LocalStorage(str(tmp_path / "store"))
    p0c_artifacts.set_storage_override(storage)
    monkeypatch.setenv("ARTIFACT_SPOOL_DIR", str(tmp_path / "spool"))
    admin = client.post("/admin/v1/bootstrap", headers=BOOT).json()["token"]
    def mk(typ):
        return client.post("/admin/v1/principals", json={"type": typ},
                           headers={"Authorization": f"Bearer {admin}"}).json()
    cg, cg2, m1, m2 = mk("chatgpt"), mk("chatgpt"), mk("muse"), mk("muse")
    H = lambda p: {"Authorization": f"Bearer {p['token']}"}
    yield {"admin": admin, "cg": cg, "cg2": cg2, "m1": m1, "m2": m2, "H": H,
           "storage": storage, "tmp": tmp_path}
    p0c_artifacts.set_storage_override(None)

def claimed(env, ack=True):
    H = env["H"]
    tt = "t-" + uuid.uuid4().hex[:8]
    tid = client.post("/chatgpt/v1/tasks", json={"objective": "o", "task_type": tt},
                      headers=H(env["cg"])).json()["task_id"]
    c = client.post("/muse/v1/tasks/claim", headers=H(env["m1"]), json={
        "supported_task_types": [tt], "claim_request_id": uuid.uuid4().hex}).json()["tasks"][0]
    assert c["task_id"] == tid
    if ack:
        client.post(f"/muse/v1/tasks/{tid}/ack", headers=H(env["m1"]),
                    json={"lease_id": c["lease_id"], "fencing_token": c["fencing_token"]})
    return tid, c

def upload(env, tid, c, data=PNG, ct="image/png", name="a.png", idem=None, who=None, **extra):
    files = {"file": (name, data, ct)}
    form = {"lease_id": c["lease_id"], "fencing_token": str(c["fencing_token"]),
            "idempotency_key": idem or uuid.uuid4().hex, "content_type": ct, **extra}
    return client.post(f"/muse/v1/tasks/{tid}/artifacts", files=files, data=form,
                       headers=env["H"](who or env["m1"]))

def test_basic_claimed_running_download_result(env):
    for ack in (False, True):  # Q1 claimed allowed
        tid, c = claimed(env, ack=ack)
        r = upload(env, tid, c)
        assert r.status_code == 201, r.text
        a = r.json()
        assert a["sha256"] == hashlib.sha256(PNG).hexdigest() and a["size_bytes"] == len(PNG)
        assert a["content_type"] == "image/png" and "storage" not in str(a)
        db = SessionLocal(); row = db.get(Artifact, a["artifact_id"])
        assert row.owner_principal_id == env["cg"]["principal_id"]
        assert row.execution_id == c["execution_id"]
        assert row.uploaded_by_principal_id == env["m1"]["principal_id"]; db.close()
        d = client.get(f"/chatgpt/v1/artifacts/{a['artifact_id']}/download",
                       headers=env["H"](env["cg"]))
        assert d.status_code == 200 and d.content == PNG
        assert d.headers["x-artifact-sha256"] == a["sha256"]
        assert "attachment" in d.headers["content-disposition"]
        # non-owner 404
        assert client.get(f"/chatgpt/v1/artifacts/{a['artifact_id']}/download",
                          headers=env["H"](env["cg2"])).status_code == 404
        # result referencing own artifact (need running for result? lease allows claimed)
        if not ack:
            client.post(f"/muse/v1/tasks/{tid}/ack", headers=env["H"](env["m1"]),
                        json={"lease_id": c["lease_id"], "fencing_token": c["fencing_token"]})
        rr = client.post(f"/muse/v1/tasks/{tid}/result", headers=env["H"](env["m1"]), json={
            "schema_version": "1.0", "lease_id": c["lease_id"],
            "fencing_token": c["fencing_token"], "execution_id": c["execution_id"],
            "status": "succeeded", "summary": "ok", "artifacts": [a["artifact_id"]]})
        assert rr.status_code == 200, rr.text

def test_seven_tuple_matrix(env):
    tid, c = claimed(env)
    assert upload(env, tid, c, who=env["m2"]).status_code == 404  # not lease owner
    assert upload(env, tid, {**c, "lease_id": "x"}).status_code == 409
    assert upload(env, tid, {**c, "fencing_token": c["fencing_token"] + 9}).status_code == 409
    assert upload(env, tid, c, who=env["cg"]).status_code == 403
    assert upload(env, tid, c, execution_id="self").status_code == 422
    assert upload(env, tid, c, task_id=tid).status_code == 422
    # expired lease 410
    db = SessionLocal(); t = db.get(Task, tid)
    t.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.commit(); db.close()
    assert upload(env, tid, c).status_code == 410
    # cancel_requested 409
    tid2, c2 = claimed(env)
    client.post(f"/chatgpt/v1/tasks/{tid2}/cancel", headers=env["H"](env["cg"]))
    assert upload(env, tid2, c2).status_code == 409
    # terminal 409
    tid3, c3 = claimed(env)
    client.post(f"/muse/v1/tasks/{tid3}/result", headers=env["H"](env["m1"]), json={
        "schema_version": "1.0", "lease_id": c3["lease_id"],
        "fencing_token": c3["fencing_token"], "execution_id": c3["execution_id"],
        "status": "succeeded", "summary": "ok"})
    assert upload(env, tid3, c3).status_code in (409, 404)

def test_content_matrix(env):
    tid, c = claimed(env)
    assert upload(env, tid, c, data=b"").status_code == 422
    cases = [
        (PNG, "image/png", 201), (b"\xff\xd8\xff" + b"x" * 50, "image/jpeg", 201),
        (b"%PDF-1.7 x", "application/pdf", 201),
        (b"PK\x03\x04" + b"x" * 50, "application/zip", 201),
        (b'{"a":1}', "application/json", 201), ("héllo".encode(), "text/plain", 201),
        (PNG, "image/jpeg", 415), (b"not json", "application/json", 415),
        (b"\x7fELF" + b"x" * 50, "text/plain", 415),
        (b"\xff\xfe bad utf8", "text/plain", 415),
        (b"a\x00b", "text/plain", 415), (PNG, "application/octet-stream", 415),
    ]
    for data, ct, want in cases:
        r = upload(env, tid, c, data=data, ct=ct, name="f.bin")
        assert r.status_code == want, (ct, r.status_code, r.text)

def test_idempotency(env):
    tid, c = claimed(env)
    idem = uuid.uuid4().hex
    r1 = upload(env, tid, c, idem=idem); assert r1.status_code == 201
    r2 = upload(env, tid, c, idem=idem)
    assert r2.status_code == 200 and r2.json()["artifact_id"] == r1.json()["artifact_id"]
    assert upload(env, tid, c, data=PNG + b"y", idem=idem).status_code == 409
    items, _ = env["storage"].list_keys("")
    assert len(items) == 1  # exactly one stored copy
    # Q2: replay after lease expiry rejected, no metadata leak
    db = SessionLocal(); t = db.get(Task, tid)
    t.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.commit(); db.close()
    assert upload(env, tid, c, idem=idem).status_code == 410

def test_result_reference_and_list_pagination(env):
    tid, c = claimed(env)
    ids = [upload(env, tid, c).json()["artifact_id"] for _ in range(3)]
    tid2, c2 = claimed(env)
    other = upload(env, tid2, c2).json()["artifact_id"]
    base = {"schema_version": "1.0", "lease_id": c["lease_id"],
            "fencing_token": c["fencing_token"], "execution_id": c["execution_id"],
            "status": "succeeded", "summary": "ok"}
    for bad in ([other], [uuid.uuid4().hex]):
        r = client.post(f"/muse/v1/tasks/{tid}/result", headers=env["H"](env["m1"]),
                        json={**base, "artifacts": bad})
        assert r.status_code == 422, r.text
    lst = client.get(f"/chatgpt/v1/tasks/{tid}/artifacts?limit=2",
                     headers=env["H"](env["cg"])).json()
    assert len(lst["items"]) == 2 and lst["next_cursor"]
    assert lst["items"][0]["content_type"] == "image/png" and "task_id" in lst["items"][0]
    lst2 = client.get(f"/chatgpt/v1/tasks/{tid}/artifacts?limit=2&cursor={lst['next_cursor']}",
                      headers=env["H"](env["cg"])).json()
    assert len(lst2["items"]) == 1 and lst2["next_cursor"] is None
    assert client.get(f"/chatgpt/v1/tasks/{tid}/artifacts?limit=0",
                      headers=env["H"](env["cg"])).status_code == 422

def test_filename_header_and_corrupt_download(env):
    tid, c = claimed(env)
    r = upload(env, tid, c, name='../evil";\r\n名.png')
    assert r.status_code == 201, r.text
    aid = r.json()["artifact_id"]
    d = client.get(f"/chatgpt/v1/artifacts/{aid}/download", headers=env["H"](env["cg"]))
    cd = d.headers["content-disposition"]
    assert "filename*=" in cd and '"' not in cd.split('filename="')[1].split('"')[0].replace("_", "")
    # corrupt stored bytes -> 503, no corrupt bytes in body, spool cleaned
    db = SessionLocal(); row = db.get(Artifact, aid)
    key = row.storage_key; db.close()
    env["storage"].put(key, b"corrupted-bytes")
    d2 = client.get(f"/chatgpt/v1/artifacts/{aid}/download", headers=env["H"](env["cg"]))
    assert d2.status_code == 503 and b"corrupted" not in d2.content
    assert not os.path.exists(os.environ["ARTIFACT_SPOOL_DIR"]) or os.listdir(os.environ["ARTIFACT_SPOOL_DIR"]) == []

def test_auth_before_body_and_storage_fault(env):
    tid, c = claimed(env)
    big = b"x" * (2 * 1024 * 1024)
    r = client.post(f"/muse/v1/tasks/{tid}/artifacts",
                    files={"file": ("a.png", big, "image/png")},
                    data={"lease_id": c["lease_id"], "fencing_token": "1",
                          "idempotency_key": "k", "content_type": "image/png"})
    assert r.status_code == 401
    r = client.post(f"/muse/v1/tasks/{tid}/artifacts",
                    files={"file": ("a.png", big, "image/png")},
                    data={"lease_id": c["lease_id"], "fencing_token": "1",
                          "idempotency_key": "k", "content_type": "image/png"},
                    headers=env["H"](env["cg"]))
    assert r.status_code == 403
    assert not os.path.exists(os.environ["ARTIFACT_SPOOL_DIR"]) or os.listdir(os.environ["ARTIFACT_SPOOL_DIR"]) == []
    items, _ = env["storage"].list_keys(""); assert items == []
    db = SessionLocal()
    denied = [o for o in db.query(AuditOutbox).all()
              if (o.payload or {}).get("action") == "artifact.upload"
              and (o.payload or {}).get("outcome") == "denied"]
    assert len(denied) >= 2; db.close()
    # storage fault -> 503 no metadata
    class Boom(LocalStorage):
        def put_stream(self, *a): raise RuntimeError("boom")
    p0c_artifacts.set_storage_override(Boom(str(env["tmp"] / "boom")))
    assert upload(env, tid, c).status_code == 503
    db = SessionLocal(); assert db.query(Artifact).count() == 0; db.close()

def test_transfer_syncs_owner(env):
    tid, c = claimed(env)
    aid = upload(env, tid, c).json()["artifact_id"]
    r = client.post(f"/admin/v1/tasks/{tid}/transfer",
                    json={"target_principal_id": env["cg2"]["principal_id"], "reason": "move"},
                    headers={"Authorization": f"Bearer {env['admin']}"})
    assert r.status_code == 200, r.text
    assert client.get(f"/chatgpt/v1/artifacts/{aid}/download",
                      headers=env["H"](env["cg2"])).status_code == 200
    assert client.get(f"/chatgpt/v1/artifacts/{aid}/download",
                      headers=env["H"](env["cg"])).status_code == 404

def test_reclaim_orphan_and_fencing(env):
    from app.reclaim import run_reclaim, claim_op, heartbeat, settle_op
    tid, c = claimed(env)
    aid = upload(env, tid, c).json()["artifact_id"]
    st = env["storage"]
    st.put("orphan-old/file.bin", b"orphan")
    st.put("orphan-young/file.bin", b"young")
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    for k in ("orphan-old/file.bin",):
        p = st._path(k); os.utime(p, (old.timestamp(), old.timestamp()))
    db = SessionLocal()
    rep = run_reclaim(db, st, min_age_seconds=3600)
    assert rep["deleted"] == 1 and rep["skipped_young"] == 1, rep
    assert not st.exists("orphan-old/file.bin") and st.exists("orphan-young/file.bin")
    row = db.get(Artifact, aid); assert st.exists(row.storage_key)
    ops = db.query(ArtifactReclaimOp).all()
    assert len(ops) == 1 and ops[0].status == "completed"
    audits = [o.payload.get("action") for o in db.query(AuditOutbox).all()]
    assert audits.count("artifact.orphan_reclaim.intent") == 1
    assert audits.count("artifact.orphan_reclaim.completed") == 1
    # R11 same-generation expiry: heartbeat + settle must fail after expiry
    op = ArtifactReclaimOp(op_type="object_delete", storage_key="x/y", status="pending")
    db.add(op); db.commit(); op_id = op.op_id
    gen = claim_op(db, op_id, "workerA", lease_seconds=60)
    assert gen == 1
    assert heartbeat(db, op_id, "workerA", gen) == 1
    o = db.get(ArtifactReclaimOp, op_id)
    o.claim_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.commit()
    assert heartbeat(db, op_id, "workerA", gen) == 0  # no same-gen revival
    assert settle_op(db, op_id, "workerA", gen, "completed") == 0
    gen2 = claim_op(db, op_id, "workerB", lease_seconds=60)
    assert gen2 == 2
    assert settle_op(db, op_id, "workerA", gen, "completed") == 0  # stale gen
    assert settle_op(db, op_id, "workerB", gen2, "completed") == 1
    db.close()

def test_reclaim_enum_failure_fail_closed(env):
    from app.reclaim import run_reclaim
    class BadEnum(LocalStorage):
        def list_keys(self, *a): raise RuntimeError("enum down")
    st = BadEnum(str(env["tmp"] / "s2")); st.put("o/f", b"x")
    db = SessionLocal()
    rep = run_reclaim(db, st, min_age_seconds=0)
    assert rep["incomplete"] is True and rep["deleted"] == 0
    assert st.exists("o/f"); db.close()

def test_streaming_memory_and_no_legacy_put(env):
    tid, c = claimed(env)
    calls = {"put": 0, "get": 0}
    orig_put, orig_get = env["storage"].put, env["storage"].get
    env["storage"].put = lambda *a: calls.__setitem__("put", calls["put"] + 1) or orig_put(*a)
    env["storage"].get = lambda *a: calls.__setitem__("get", calls["get"] + 1) or orig_get(*a)
    data = b"\x89PNG\r\n\x1a\n" + b"y" * (5 * 1024 * 1024)
    tracemalloc.start()
    r = upload(env, tid, c, data=data)
    _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    assert r.status_code == 201, r.text
    assert calls == {"put": 0, "get": 0}
    print(f"5MB upload tracemalloc peak={peak/1e6:.1f}MB")

class FakeMinio:
    """In-memory S3 multipart/list/abort semantics via httpx MockTransport."""
    def __init__(self):
        import httpx
        self.objects = {}; self.uploads = {}; self.n = 0
        self.fail_abort_once = False
        def handler(req):
            from urllib.parse import urlparse, parse_qs, unquote
            u = urlparse(str(req.url)); q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            key = unquote(u.path.split("/", 2)[2]) if u.path.count("/") >= 2 else ""
            body = req.content
            if req.method == "POST" and "uploads" in q:
                self.n += 1; uid = f"up-{self.n}"
                self.uploads[uid] = {"key": key, "parts": {}}
                return httpx.Response(200, text=f"<InitiateMultipartUploadResult><UploadId>{uid}</UploadId></InitiateMultipartUploadResult>")
            if req.method == "PUT" and "partNumber" in q:
                self.uploads[q["uploadId"]]["parts"][int(q["partNumber"])] = body
                return httpx.Response(200, headers={"ETag": f'"{q["partNumber"]}"'})
            if req.method == "POST" and "uploadId" in q:
                up = self.uploads.pop(q["uploadId"])
                self.objects[up["key"]] = b"".join(up["parts"][i] for i in sorted(up["parts"]))
                return httpx.Response(200, text="<CompleteMultipartUploadResult/>")
            if req.method == "DELETE" and "uploadId" in q:
                if self.fail_abort_once:
                    self.fail_abort_once = False
                    return httpx.Response(503, text="<Error><Code>SlowDown</Code></Error>")
                if q["uploadId"] not in self.uploads:
                    return httpx.Response(404, text="<Error><Code>NoSuchUpload</Code></Error>")
                del self.uploads[q["uploadId"]]
                return httpx.Response(204)
            if req.method == "DELETE":
                self.objects.pop(key, None); return httpx.Response(204)
            if req.method == "HEAD":
                if key not in self.objects: return httpx.Response(404)
                return httpx.Response(200, headers={"Content-Length": str(len(self.objects[key]))})
            from xml.sax.saxutils import escape as _xesc
            if req.method == "GET" and "uploads" in q:
                items = sorted((u, v) for u, v in self.uploads.items()
                               if v["key"].startswith(q.get("prefix", "")))
                limit = int(q.get("max-uploads", "500"))
                start = 0
                if "upload-id-marker" in q:
                    start = [u for u, _ in items].index(q["upload-id-marker"]) + 1
                page = items[start:start + limit]; trunc = start + limit < len(items)
                xml = "<ListMultipartUploadsResult>" + "".join(
                    f"<Upload><Key>{_xesc(v['key'])}</Key><UploadId>{_xesc(u)}</UploadId>"
                    f"<Initiated>2020-01-01T00:00:00Z</Initiated></Upload>" for u, v in page)
                xml += f"<IsTruncated>{str(trunc).lower()}</IsTruncated>"
                if trunc:
                    xml += f"<NextKeyMarker>{_xesc(page[-1][1]['key'])}</NextKeyMarker><NextUploadIdMarker>{_xesc(page[-1][0])}</NextUploadIdMarker>"
                return httpx.Response(200, text=xml + "</ListMultipartUploadsResult>")
            if req.method == "GET" and q.get("list-type") == "2":
                keys = sorted(k for k in self.objects
                              if k.startswith(q.get("prefix", "")))
                limit = int(q.get("max-keys", "500"))
                start = 0
                if "continuation-token" in q:
                    start = keys.index(q["continuation-token"]) + 1
                page = keys[start:start + limit]; trunc = start + limit < len(keys)
                xml = "<ListBucketResult>" + "".join(
                    f"<Contents><Key>{_xesc(k)}</Key><Size>{len(self.objects[k])}</Size>"
                    f"<LastModified>2020-01-01T00:00:00Z</LastModified></Contents>" for k in page)
                xml += f"<IsTruncated>{str(trunc).lower()}</IsTruncated>"
                if trunc:
                    xml += f"<NextContinuationToken>{_xesc(page[-1])}</NextContinuationToken>"
                return httpx.Response(200, text=xml + "</ListBucketResult>")
            if req.method == "GET":
                if key not in self.objects: return httpx.Response(404)
                return httpx.Response(200, content=self.objects[key])
            return httpx.Response(400, text="bad")
        self.transport = httpx.MockTransport(handler)

def test_minio_multipart_and_reclaim(env, tmp_path):
    from app.storage import MinioStorage
    from app.reclaim import run_reclaim
    fake = FakeMinio()
    st = MinioStorage("http://minio.test", "bucket", "ak", "sk", transport=fake.transport)
    spool = tmp_path / "spool.bin"; data = PNG + b"z" * 1000
    spool.write_bytes(data)
    st.put_stream("aid/f.png", str(spool), len(data), hashlib.sha256(data).hexdigest())
    assert fake.objects["aid/f.png"] == data
    assert b"".join(st.open_read("aid/f.png")) == data
    items, _ = st.list_keys(""); assert [i["key"] for i in items] == ["aid/f.png"]
    # incomplete multipart: create + part, abandon -> reclaim aborts (old initiated)
    import httpx as _h
    r = st._request("POST", "orphan/f.png", b"", {"uploads": ""})
    uid = fake.uploads and list(fake.uploads)[0]
    st._request("PUT", "orphan/f.png", b"part", {"partNumber": "1", "uploadId": uid})
    page, nxt = st.list_incomplete_multipart("", None, 1)
    assert len(page) == 1 and page[0]["upload_id"] == uid
    fake.fail_abort_once = True
    db = SessionLocal()
    rep = run_reclaim(db, st, min_age_seconds=3600)
    # object aid/f.png has no DB row + old -> deleted; abort fails once -> retryable
    assert rep["failed_retryable"] == 1, rep
    assert uid in fake.uploads
    # force retry due
    op = db.query(ArtifactReclaimOp).filter_by(op_type="multipart_abort").one()
    op.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    op.claim_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    rep2 = run_reclaim(db, st, min_age_seconds=3600)
    assert rep2["aborted"] == 1 and uid not in fake.uploads, rep2
    assert st.abort_multipart("orphan/f.png", uid) == "already_gone"
    db.close()

def test_50mb_boundary(env):
    tid, c = claimed(env)
    exact = b"\x89PNG\r\n\x1a\n" + b"y" * (50 * 1024 * 1024 - 8)
    r = upload(env, tid, c, data=exact)
    assert r.status_code == 201, r.text[:200]
    over = exact + b"y"
    r2 = upload(env, tid, c, data=over)
    assert r2.status_code == 413, r2.status_code
    items, _ = env["storage"].list_keys(""); assert len(items) == 1
