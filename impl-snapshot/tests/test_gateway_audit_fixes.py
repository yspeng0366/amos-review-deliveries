"""OpenCode audit mediums: body-size precheck, OAuth rate limit, /mcp revalidate."""
import base64, hashlib, json, re
import httpx
from fastapi.testclient import TestClient
from app.gateway import Gateway, OAuthStore, MAX_BODY, MAX_FORM

CLIENTS = {"chatgpt": {"redirect_uris": ["https://cb.example/cb"], "type": "public"}}
SUBJECTS = {"alice": {"hub_principal_id": "p-alice", "hub_token": "hub-alice"}}
VERIFIER = "verifier-1234567890-abcdefghij"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()

def make(**kw):
    g = Gateway(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})),
                store=OAuthStore(), clients=dict(CLIENTS), subject_map=SUBJECTS,
                subject_provider=lambda req: "alice", **kw)
    return g, TestClient(g.app, follow_redirects=False)

def token(g, c):
    uri = CLIENTS["chatgpt"]["redirect_uris"][0]
    r = c.get("/authorize", params={"client_id": "chatgpt", "redirect_uri": uri,
        "response_type": "code", "code_challenge": CHALLENGE, "code_challenge_method": "S256"})
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = c.post("/authorize/consent", data={"consent_nonce": nonce, "decision": "approve"})
    code = re.search(r"code=([^&]+)", r.headers["location"]).group(1)
    t = c.post("/token", data={"grant_type": "authorization_code", "code": code,
        "code_verifier": VERIFIER, "redirect_uri": uri, "resource": g.resource, "client_id": "chatgpt"})
    assert t.status_code == 200, t.text
    return t.json()

def test_oversized_mcp_body_413_and_form_413():
    g, c = make(); tok = token(g, c)
    h = {"Authorization": f"Bearer {tok['access_token']}", "Content-Type": "application/json"}
    r = c.post("/mcp", content=b"x" * (MAX_BODY + 1), headers=h)
    assert r.status_code == 413
    r = c.post("/token", content=b"x=" + b"y" * (MAX_FORM + 1),
               headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413
    # declared length alone triggers rejection (stream cap covers chunked)
    r = c.post("/mcp", content=b"{}", headers={**h, "Content-Length": str(MAX_BODY + 5)})
    assert r.status_code == 413

def test_oauth_rate_limit_token_revoke_authorize():
    g, c = make(oauth_rate_per_min=3)
    codes = [c.post("/token", data={"grant_type": "authorization_code", "code": "bad",
             "client_id": "chatgpt"}).status_code for _ in range(5)]
    assert codes[:3] == [400, 400, 400] and codes[3:] == [429, 429], codes
    g2, c2 = make(oauth_rate_per_min=2)
    codes = [c2.post("/revoke", data={"token": "x", "client_id": "chatgpt"}).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429], codes
    g3, c3 = make(oauth_rate_per_min=2)
    uri = CLIENTS["chatgpt"]["redirect_uris"][0]
    codes = [c3.get("/authorize", params={"client_id": "chatgpt", "redirect_uri": uri,
             "response_type": "code", "code_challenge": CHALLENGE,
             "code_challenge_method": "S256"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429], codes

def test_mcp_revalidates_token_at_dispatch():
    g, c = make(); tok = token(g, c)
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    init = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 0,
                  "method": "initialize",
                  "params": {"protocolVersion": "2025-06-18"}})
    h.update({"Mcp-Session-Id": init.headers["mcp-session-id"],
              "MCP-Protocol-Version": "2025-06-18"})
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": "amos_get_task", "arguments": {"task_id": "t1"}}}
    r = c.post("/mcp", json=msg, headers=h)
    assert r.status_code == 200 and r.json()["result"]["isError"] is False
    # revoke after initial auth would pass; dispatch revalidation must 401
    g.revoke(tok["access_token"], "chatgpt")
    r = c.post("/mcp", json=msg, headers=h)
    assert r.status_code == 401
    # expiry during slow upload: simulate by expiring row, same 401
    g2, c2 = make(); tok2 = token(g2, c2)
    g2.store._x("UPDATE access SET exp=0")
    r = c2.post("/mcp", json=msg, headers={"Authorization": f"Bearer {tok2['access_token']}"})
    assert r.status_code == 401

# ---- Rev2: bounded limiter keys + single-worker constraint ----
import time as _time
import pytest
from app.gateway import BoundedSlidingWindow

def test_unregistered_client_ids_do_not_grow_limiter_keys():
    g, c = make(oauth_rate_per_min=100000)
    for i in range(300):
        r = c.get("/authorize", params={"client_id": f"evil-{i}", "redirect_uri": "https://x/cb",
            "response_type": "code", "code_challenge": CHALLENGE, "code_challenge_method": "S256"})
        assert r.status_code == 400
    # only the per-IP key exists; no per-client keys minted pre-validation
    assert len(g.oauth_hits) == 1, list(g.oauth_hits)
    # unknown form client_id on /token likewise mints no client key
    for i in range(50):
        c.post("/token", data={"grant_type": "authorization_code", "code": "bad",
                               "client_id": f"ghost-{i}"})
    assert all(k[1] == "ip" for k in g.oauth_hits), list(g.oauth_hits)

def test_limiter_key_cap_fail_closed_and_expiry_prunes():
    lim = BoundedSlidingWindow(limit=5, max_keys=3)
    now = _time.time()
    assert lim.allow(["a"], now) and lim.allow(["b"], now) and lim.allow(["c"], now)
    assert not lim.allow(["d"], now)          # cap: new key fails closed
    assert len(lim) == 3
    assert lim.allow(["a"], now)              # existing key unaffected
    lim.prune(now + 61)                        # window expiry deletes keys
    assert len(lim) == 0
    assert lim.allow(["d"], now + 61)

def test_registered_client_limit_still_enforced():
    g, c = make(oauth_rate_per_min=2)
    uri = CLIENTS["chatgpt"]["redirect_uris"][0]
    codes = [c.get("/authorize", params={"client_id": "chatgpt", "redirect_uri": uri,
             "response_type": "code", "code_challenge": CHALLENGE,
             "code_challenge_method": "S256"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429], codes

def test_multi_worker_refused(monkeypatch):
    with pytest.raises(ValueError, match="single-process"):
        make(workers=2)
    monkeypatch.setenv("AMOS_GATEWAY_WORKERS", "4")
    with pytest.raises(ValueError, match="single-process"):
        make()
    monkeypatch.setenv("AMOS_GATEWAY_WORKERS", "1")
    g, _ = make(); assert g.workers == 1

def test_revoke_during_body_read_race_401_no_dispatch():
    """GA-R3-1: token valid at entry _auth, revoked while body streams;
    dispatch revalidation (not entry auth) must 401, hub never called."""
    import asyncio
    calls = []
    g = Gateway(transport=httpx.MockTransport(
            lambda r: calls.append(r) or httpx.Response(200, json={"ok": True})),
        store=OAuthStore(), clients=dict(CLIENTS), subject_map=SUBJECTS,
        subject_provider=lambda req: "alice")
    c = TestClient(g.app, follow_redirects=False)
    tok = token(g, c)
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18"}}).encode()
    async def run():
        started, release = asyncio.Event(), asyncio.Event()
        sent = []
        chunks = [(body[:10], True), (body[10:], False)]
        async def receive():
            chunk, more = chunks.pop(0)
            if more:
                started.set(); await release.wait()
            return {"type": "http.request", "body": chunk, "more_body": more}
        async def send(m): sent.append(m)
        scope = {"type": "http", "method": "POST", "path": "/mcp", "headers": [
            (b"authorization", f"Bearer {tok['access_token']}".encode()),
            (b"content-type", b"application/json")], "client": ("1.2.3.4", 1), "query_string": b"", "scheme": "http", "server": ("t", 80), "http_version": "1.1"}
        task = asyncio.create_task(g.app(scope, receive, send))
        await asyncio.wait_for(started.wait(), 5)   # entry auth passed, body paused
        g.revoke(tok["access_token"], "chatgpt")    # revoke mid-upload
        release.set()
        await asyncio.wait_for(task, 5)
        return sent
    sent = asyncio.run(run())
    status = [m["status"] for m in sent if m["type"] == "http.response.start"][0]
    assert status == 401, sent
    assert calls == []            # hub never dispatched
    assert g.sessions == {}       # no orphan initialize session

def test_workers_undeclared_or_invalid_fail_closed(monkeypatch):
    monkeypatch.delenv("AMOS_GATEWAY_WORKERS", raising=False)
    with pytest.raises(ValueError, match="undeclared"):
        make()
    monkeypatch.setenv("AMOS_GATEWAY_WORKERS", "many")
    with pytest.raises(ValueError, match="integer"):
        make()
    monkeypatch.setenv("AMOS_GATEWAY_WORKERS", "")
    with pytest.raises(ValueError, match="undeclared"):
        make()

def test_second_process_gateway_startup_refused(tmp_path):
    """GA-R2-1: real multi-process negative — a second OS process
    constructing Gateway on the same lock must fail, even declaring
    workers=1 (the lying-declaration / uvicorn --workers N case)."""
    import subprocess, sys, os, time
    lock = str(tmp_path / "gw.lock")
    env = {**os.environ, "AMOS_GATEWAY_WORKERS": "1",
           "AMOS_GATEWAY_LOCK_PATH": lock}
    code = ("from app.gateway import Gateway; Gateway(); "
            "print('READY', flush=True); import time; time.sleep(30)")
    first = subprocess.Popen([sys.executable, "-c", code], cwd=os.path.join(os.path.dirname(__file__), ".."),
                             env=env, stdout=subprocess.PIPE, text=True)
    try:
        assert first.stdout.readline().strip() == "READY"
        second = subprocess.run([sys.executable, "-c", code], cwd=os.path.join(os.path.dirname(__file__), ".."),
                                env=env, capture_output=True, text=True, timeout=30)
        assert second.returncode != 0, second.stdout
        assert "single-process lock" in second.stderr, second.stderr
    finally:
        first.kill(); first.wait()

def test_uvicorn_multi_worker_startup_fails(tmp_path):
    """GA-R2-1 startup-level: uvicorn --workers 2 workers must refuse
    (supervisor may respawn them, but none may serve successfully)."""
    import subprocess, sys, os, socket, time, urllib.request
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    env = {**os.environ, "AMOS_GATEWAY_WORKERS": "1",
           "AMOS_GATEWAY_LOCK_PATH": str(tmp_path / "gw2.lock"),
           "AMOS_GATEWAY_STARTUP_GRACE": "2"}
    log = open(tmp_path / "uvicorn.log", "w+")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.gateway_app:app",
         "--host", "127.0.0.1", "--port", str(port), "--workers", "2"],
        cwd=os.path.join(os.path.dirname(__file__), ".."), env=env,
        stdout=log, stderr=subprocess.STDOUT, text=True)
    served = False
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/.well-known/oauth-authorization-server",
                        timeout=1) as r:
                    served = r.status == 200
                    if served: break
            except Exception:
                pass
            log.flush(); log.seek(0)
            if "multi-process startup" in log.read():
                break
            time.sleep(0.5)
        log.flush(); log.seek(0); out = log.read()
        assert not served, f"multi-worker gateway served successfully:\n{out[-2000:]}"
        assert "multi-process startup" in out or "single-process lock" in out, out[-2000:]
    finally:
        proc.kill(); proc.wait(); log.close()

def test_gateway_main_fixed_single_worker_no_override():
    import inspect
    from app import gateway_main
    src = inspect.getsource(gateway_main.main)
    assert "workers=1" in src
    with pytest.raises(SystemExit, match="no arguments"):
        gateway_main.main(["--workers", "4"])

def test_lock_path_off_optout_refused(monkeypatch):
    monkeypatch.setenv("AMOS_GATEWAY_WORKERS", "1")
    monkeypatch.setenv("AMOS_GATEWAY_LOCK_PATH", "off")
    with pytest.raises(ValueError, match="cannot be disabled"):
        make()

def test_prefork_children_cannot_inherit_lock_or_serve(tmp_path):
    """GA-R3-1: parent constructs Gateway (holds flock), forks two
    children (Gunicorn preload shape). Children must neither
    construct a Gateway on the inherited lock nor serve requests
    through the inherited app; parent lock must survive child
    failure (child must not close the shared flock fd)."""
    import os, subprocess, sys
    if not hasattr(os, "fork"):
        pytest.skip("fork unavailable")
    lock = str(tmp_path / "fork.lock")
    g = Gateway(workers=1, lock_path=lock)
    results = []
    for _ in range(2):
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:  # child: report via pipe, never return to pytest
            try:
                os.close(r)
                out = []
                try:
                    Gateway(workers=1, lock_path=lock)
                    out.append("construct=OK")
                except ValueError as e:
                    out.append("construct=REFUSED:" + ("fork" in str(e) and "fork" or str(e)))
                # inherited app must refuse to serve (503 fork guard)
                import asyncio
                sent = []
                async def receive():
                    return {"type": "http.request", "body": b""}
                async def send(m):
                    sent.append(m)
                scope = {"type": "http", "method": "GET",
                         "path": "/.well-known/oauth-authorization-server",
                         "headers": [], "client": ("1.2.3.4", 1),
                         "query_string": b"", "scheme": "http",
                         "server": ("t", 80), "http_version": "1.1"}
                asyncio.run(g.app(scope, receive, send))
                status = [m["status"] for m in sent
                          if m["type"] == "http.response.start"][0]
                out.append(f"serve={status}")
                os.write(w, " ".join(out).encode())
            finally:
                os._exit(0)
        os.close(w)
        data = os.read(r, 4096).decode(); os.close(r)
        os.waitpid(pid, 0)
        results.append(data)
    assert results == ["construct=REFUSED:fork serve=503"] * 2, results
    # parent still holds the lock: independent process refused
    env = {**os.environ, "AMOS_GATEWAY_WORKERS": "1",
           "AMOS_GATEWAY_LOCK_PATH": lock,
           "AMOS_GATEWAY_STARTUP_GRACE": "0"}
    second = subprocess.run(
        [sys.executable, "-c", "from app.gateway import Gateway; Gateway()"],
        cwd=os.path.join(os.path.dirname(__file__), ".."), env=env,
        capture_output=True, text=True, timeout=30)
    assert second.returncode != 0, second.stdout
    assert "single-process lock" in second.stderr, second.stderr
