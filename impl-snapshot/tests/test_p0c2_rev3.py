"""P0-C2 Revision 3 tests: C2-I1-R2 storage hard deadline.

Real-HTTP fault injection: a local S3-shaped HTTP server stalls or
slows storage writes/reads; the app (uvicorn subprocess, shortened
processing budget) must terminate within budget + small tolerance and
leave spool/object/multipart/DB/audit consistent. Multipart parts
share one absolute deadline (no fresh allowance per request).
"""
import os, socket, sqlite3, threading, time, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote
import httpx
import pytest
from test_p0c2_rev2 import Server, PNG, _wait_spool_empty

class FaultS3:
    """Minimal S3 multipart/GET/HEAD/DELETE over real HTTP with
    injectable stall/slow behaviour. State is asserted by tests."""
    def __init__(self):
        self.objects = {}; self.uploads = {}; self.aborted = []
        self.mode = "normal"       # normal|stall_part|slow_parts|stall_get|trickle_get
        self.part_delay = 0.0
        self.stall_seconds = 6.0  # configurable: Rev3 uses 12s >> budget
        self.lock = threading.Lock()
        self.get_started = threading.Event()
        outer = self
        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def _send(self, code, body=b"", headers=None):
                try:
                    self.send_response(code)
                    for k, v in (headers or {}).items():
                        self.send_header(k, v)
                    if not any(k.lower() == "content-length" for k in (headers or {})):
                        self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if body and self.command != "HEAD":
                        self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            def _parts(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
                key = unquote(u.path.split("/", 2)[2]) if u.path.count("/") >= 2 else ""
                return q, key
            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(n) if n else b""
            def do_POST(self):
                q, key = self._parts(); self._body()
                if "uploads" in q:
                    uid = "up-" + uuid.uuid4().hex[:8]
                    with outer.lock:
                        outer.uploads[uid] = {"key": key, "parts": {}}
                    return self._send(200, ("<InitiateMultipartUploadResult>"
                        f"<UploadId>{uid}</UploadId></InitiateMultipartUploadResult>").encode())
                if "uploadId" in q:
                    with outer.lock:
                        up = outer.uploads.pop(q["uploadId"], None)
                        if up:
                            outer.objects[up["key"]] = b"".join(
                                up["parts"][i] for i in sorted(up["parts"]))
                    return self._send(200, b"<CompleteMultipartUploadResult/>")
                self._send(400)
            def do_PUT(self):
                q, key = self._parts(); body = self._body()
                if outer.mode == "stall_part":
                    time.sleep(outer.stall_seconds)  # client must abort at its deadline
                elif outer.mode == "slow_parts":
                    time.sleep(outer.part_delay)
                with outer.lock:
                    up = outer.uploads.get(q.get("uploadId", ""))
                    if up is not None:
                        up["parts"][int(q["partNumber"])] = body
                self._send(200, b"", {"ETag": f'"{q.get("partNumber", "1")}"'})
            def do_GET(self):
                outer.get_started.set()
                q, key = self._parts()
                if outer.mode == "stall_get":
                    time.sleep(outer.stall_seconds)
                    return self._send(200, outer.objects.get(key, b""))
                data = outer.objects.get(key)
                if data is None:
                    return self._send(404, b"<Error><Code>NoSuchKey</Code></Error>")
                if outer.mode == "trickle_get":
                    try:
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data[:100]); self.wfile.flush()
                        time.sleep(6)  # stall mid-body
                        self.wfile.write(data[100:])
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return
                self._send(200, data)
            def do_HEAD(self):
                q, key = self._parts()
                data = outer.objects.get(key)
                if data is None:
                    return self._send(404)
                self._send(200, b"", {"Content-Length": str(len(data))})
            def do_DELETE(self):
                q, key = self._parts()
                with outer.lock:
                    if "uploadId" in q:
                        outer.aborted.append(q["uploadId"])
                        outer.uploads.pop(q["uploadId"], None)
                    else:
                        outer.objects.pop(key, None)
                self._send(204)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
    def env(self):
        return {"MINIO_ENDPOINT": f"http://127.0.0.1:{self.port}",
                "MINIO_BUCKET": "amos-artifacts",
                "MINIO_ACCESS_KEY": "test-access-not-a-real-secret",
                "MINIO_SECRET_KEY": "test-secret-not-a-real-secret"}
    def stop(self):
        self.httpd.shutdown()

def _audit_reasons(srv):
    con = sqlite3.connect(srv.dbfile)
    try:
        rows = con.execute("SELECT payload FROM audit_outbox").fetchall()
    finally:
        con.close()
    import json
    return [json.loads(r[0]).get("failure_reason") for r in rows]

def _assert_server_budget(resp, budget, label=""):
    """R18-R1: strict server-side stage timing (Lane B Rev4 pattern).
    detail.timing segments are measured inside the handler, so they
    prove the processing budget itself is enforced; client elapsed
    (receive/auth/scheduling outside the budget) stays only a broad
    outer bound at the call sites. Tolerances mirror Lane B:
    to_exceeded <= budget + 0.5 put-join grace + 0.25 scheduling eps;
    cleanup_audit <= 0.75; server_process <= budget + 1.0 + 0.25."""
    detail = resp.json()["detail"]
    assert detail["code"] == "process_budget_exceeded", detail
    t = detail["timing"]
    print(f"{label} server timing: {t}")
    assert t["budget_s"] == budget, t
    assert t["to_exceeded_s"] <= budget + 0.75, t
    assert t["cleanup_audit_s"] <= 0.75, t
    assert t["server_process_s"] <= budget + 1.25, t
    return t

def _wait_aborted(s3, timeout=10.0):
    """Abort runs under a 0.5s storage deadline; under load the DELETE
    may land after the 503 response. Poll instead of asserting instant
    cleanup (still fails if abort never happens)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not s3.uploads and len(s3.aborted) == 1:
            return True
        time.sleep(0.05)
    return not s3.uploads and len(s3.aborted) == 1

@pytest.fixture()
def fault(tmp_path):
    s3 = FaultS3()
    srv = Server(tmp_path, {**s3.env(), "ARTIFACT_PROCESS_BUDGET_S": "1"})
    yield s3, srv
    srv.stop(); s3.stop()

def test_storage_write_stall_hard_deadline(fault):
    s3, srv = fault
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    s3.mode = "stall_part"
    t0 = time.monotonic()
    r = srv.upload(tid, c, m1)
    elapsed = time.monotonic() - t0
    assert r.status_code == 503, r.text
    assert "process_budget_exceeded" in r.text
    _assert_server_budget(r, 1, "write stall")
    assert elapsed < 4.5, f"write stall not bounded: {elapsed:.2f}s (budget 1s)"
    assert _wait_spool_empty(srv)
    assert srv.artifact_rows() == 0
    assert s3.objects == {} and _wait_aborted(s3)
    assert "process_budget_exceeded" in _audit_reasons(srv)
    # same lease still usable after the aborted write
    s3.mode = "normal"
    r = srv.upload(tid, c, m1)
    assert r.status_code == 201, r.text

def test_multipart_parts_share_one_deadline(tmp_path):
    s3 = FaultS3(); s3.mode = "slow_parts"; s3.part_delay = 0.7
    srv = Server(tmp_path, {**s3.env(), "ARTIFACT_PROCESS_BUDGET_S": "1.2"})
    try:
        cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
        tid, c = srv.claimed(cg, m1)
        big = b"\x89PNG\r\n\x1a\n" + b"y" * (9 * 1024 * 1024)  # 2 parts
        t0 = time.monotonic()
        r = srv.upload(tid, c, m1, data=big)
        elapsed = time.monotonic() - t0
        # part1 0.7s ok; part2 gets only remaining ~0.5s, not a fresh
        # allowance: total ~1.2s budget, well under 0.7+0.7+complete.
        assert r.status_code == 503, r.text
        assert "process_budget_exceeded" in r.text
        _assert_server_budget(r, 1.2, "multipart shared deadline")
        assert elapsed < 3.5, f"multipart deadline not shared: {elapsed:.2f}s"
        assert _wait_spool_empty(srv) and srv.artifact_rows() == 0
        assert s3.objects == {} and _wait_aborted(s3)
        assert "process_budget_exceeded" in _audit_reasons(srv)
    finally:
        srv.stop(); s3.stop()

def test_storage_read_stall_and_trickle_hard_deadline(fault):
    s3, srv = fault
    cg, m1 = srv.principal("chatgpt"), srv.principal("muse")
    tid, c = srv.claimed(cg, m1)
    r = srv.upload(tid, c, m1, data=PNG + b"z" * 5000)
    assert r.status_code == 201, r.text
    aid = r.json()["artifact_id"]
    for mode in ("stall_get", "trickle_get"):
        s3.mode = mode
        t0 = time.monotonic()
        d = httpx.get(f"{srv.base}/chatgpt/v1/artifacts/{aid}/download",
                      headers={"Authorization": f"Bearer {cg['token']}"}, timeout=30)
        elapsed = time.monotonic() - t0
        assert d.status_code == 503, (mode, d.text)
        assert "process_budget_exceeded" in d.text
        _assert_server_budget(d, 1, mode)
        assert elapsed < 4.5, f"{mode} not bounded: {elapsed:.2f}s (budget 1s)"
        assert _wait_spool_empty(srv)
        assert srv.artifact_rows() == 1  # metadata untouched, not half-visible
    assert _audit_reasons(srv).count("process_budget_exceeded") == 2
    s3.mode = "normal"
    d = httpx.get(f"{srv.base}/chatgpt/v1/artifacts/{aid}/download",
                  headers={"Authorization": f"Bearer {cg['token']}"}, timeout=30)
    assert d.status_code == 200 and d.content == PNG + b"z" * 5000
    assert _wait_spool_empty(srv)
