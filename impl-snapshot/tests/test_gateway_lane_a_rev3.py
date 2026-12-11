"""Lane A Rev3: scope enforcement, mandatory client_id, cross-process
atomic single-use/rotation, strict tool schemas (A-REV2-1..3 + schema)."""
import base64, hashlib, multiprocessing as mp, re, time
import httpx
from fastapi.testclient import TestClient
from app.gateway import Gateway, OAuthStore

CLIENTS = {"chatgpt": {"redirect_uris": ["https://cb.example/cb"]}}
SUBJECTS = {"alice": {"hub_principal_id": "p-alice", "hub_token": "hub-alice"}}
VERIFIER = "verifier-1234567890-abcdefghij"
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()

def make():
    seen = []
    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"ok": True, "path": req.url.path})
    g = Gateway(transport=httpx.MockTransport(handler), store=OAuthStore(),
                clients=CLIENTS, subject_map=SUBJECTS,
                subject_provider=lambda req: "alice")
    return g, TestClient(g.app, follow_redirects=False), seen

def token_with_scope(g, c, scope):
    r = c.get("/authorize", params={
        "client_id": "chatgpt", "redirect_uri": "https://cb.example/cb",
        "response_type": "code", "code_challenge": CHALLENGE,
        "code_challenge_method": "S256", "scope": scope})
    assert r.status_code == 200, r.text
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = c.post("/authorize/consent", data={"consent_nonce": nonce, "decision": "approve"})
    code = re.search(r"code=([^&]+)", r.headers["location"]).group(1)
    t = c.post("/token", data={"grant_type": "authorization_code", "code": code,
               "code_verifier": VERIFIER, "redirect_uri": "https://cb.example/cb",
               "resource": g.resource, "client_id": "chatgpt"})
    assert t.status_code == 200, t.text
    return t.json()

_SESS = {}
def sess_headers(c, tok):
    if tok not in _SESS:
        r = c.post("/mcp", headers={"Authorization": f"Bearer {tok}"},
                   json={"jsonrpc": "2.0", "id": 0, "method": "initialize",
                         "params": {"protocolVersion": "2025-06-18"}})
        _SESS[tok] = r.headers["mcp-session-id"]
    return {"Authorization": f"Bearer {tok}", "Mcp-Session-Id": _SESS[tok],
            "MCP-Protocol-Version": "2025-06-18"}

def call(c, tok, name, args):
    r = c.post("/mcp", headers=sess_headers(c, tok),
               json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": name, "arguments": args}})
    return r.json()["result"]

# ---- A-REV2-1 scope enforcement ----
def test_readonly_token_cannot_create_or_cancel():
    g, c, seen = make()
    tok = token_with_scope(g, c, "tasks:read-own")["access_token"]
    for name, args in [("amos_create_task", {"objective": "x", "task_type": "t"}),
                       ("amos_cancel_task", {"task_id": "t1"}),
                       ("amos_download_artifact", {"artifact_id": "a1"}),
                       ("amos_list_task_artifacts", {"task_id": "t1"})]:
        res = call(c, tok, name, args)
        assert res["status"] == 403 and res["structuredContent"]["error"] == "insufficient_scope", (name, res)
    assert seen == []  # nothing reached Hub
    assert call(c, tok, "amos_get_task", {"task_id": "t1"})["status"] == 200

def test_cancel_scope_cannot_read_artifacts_and_create_scope_only_creates():
    g, c, seen = make()
    tok = token_with_scope(g, c, "tasks:cancel-own")["access_token"]
    assert call(c, tok, "amos_cancel_task", {"task_id": "t1"})["status"] == 200
    assert call(c, tok, "amos_download_artifact", {"artifact_id": "a1"})["status"] == 403
    assert call(c, tok, "amos_get_task", {"task_id": "t1"})["status"] == 403
    tok2 = token_with_scope(g, c, "tasks:create artifacts:read-own")["access_token"]
    assert call(c, tok2, "amos_create_task", {"objective": "x", "task_type": "t"})["status"] == 200
    assert call(c, tok2, "amos_list_task_artifacts", {"task_id": "t1"})["status"] == 200
    assert call(c, tok2, "amos_cancel_task", {"task_id": "t1"})["status"] == 403

# ---- A-REV2-2 mandatory client_id ----
def _fresh_code(g, c):
    r = c.get("/authorize", params={
        "client_id": "chatgpt", "redirect_uri": "https://cb.example/cb",
        "response_type": "code", "code_challenge": CHALLENGE,
        "code_challenge_method": "S256"})
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = c.post("/authorize/consent", data={"consent_nonce": nonce, "decision": "approve"})
    return re.search(r"code=([^&]+)", r.headers["location"]).group(1)

def test_missing_and_mismatched_client_id_rejected_both_grants():
    g, c, _ = make()
    base = {"grant_type": "authorization_code", "code_verifier": VERIFIER,
            "redirect_uri": "https://cb.example/cb", "resource": g.resource}
    code = _fresh_code(g, c)
    r = c.post("/token", data={**base, "code": code})  # omitted
    assert r.status_code == 400 and r.json()["error"] == "invalid_client"
    # omission did not burn the code: correct redemption still works
    r = c.post("/token", data={**base, "code": code, "client_id": "chatgpt"})
    assert r.status_code == 200, r.text
    refresh = r.json()["refresh_token"]
    code2 = _fresh_code(g, c)
    r = c.post("/token", data={**base, "code": code2, "client_id": "evil"})
    assert r.status_code == 400
    # refresh: omitted and mismatched rejected, token not burned
    assert c.post("/token", data={"grant_type": "refresh_token",
                  "refresh_token": refresh}).status_code == 400
    assert c.post("/token", data={"grant_type": "refresh_token",
                  "refresh_token": refresh, "client_id": "evil"}).status_code == 400
    r = c.post("/token", data={"grant_type": "refresh_token",
               "refresh_token": refresh, "client_id": "chatgpt"})
    assert r.status_code == 200, r.text

# ---- strict schemas ----
def test_strict_argument_allowlist_and_types():
    g, c, seen = make()
    tok = token_with_scope(g, c, "tasks:create tasks:read-own tasks:cancel-own artifacts:read-own")["access_token"]
    res = call(c, tok, "amos_create_task",
               {"objective": "x", "task_type": "t", "surprise": 1})
    assert res["status"] == 422 and res["structuredContent"]["error"] == "unexpected_argument"
    res = call(c, tok, "amos_create_task", {"objective": 5, "task_type": "t"})
    assert res["status"] == 422
    res = call(c, tok, "amos_create_task",
               {"objective": "x", "task_type": "t", "deadline_seconds": True})
    assert res["status"] == 422  # bool is not int
    res = call(c, tok, "amos_get_task", {"task_id": "t1", "limit": 5})
    assert res["status"] == 422
    assert seen == []
    r = c.post("/mcp", headers=sess_headers(c, tok),
               json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    for tool in r.json()["result"]["tools"]:
        assert tool["inputSchema"]["additionalProperties"] is False
        assert tool["inputSchema"]["properties"]

# ---- A-REV2-3 cross-process atomicity ----
def _worker(path, op, secret, q, barrier):
    store = OAuthStore(path)  # own connection, own process
    barrier.wait()
    if op == "code": out = store.pop_code(secret)
    elif op == "consent": out = store.pop_consent(secret)
    else: out = store.rotate_refresh(secret)
    q.put(1 if out and not out.get("reuse") else 0)

def _race(tmp_path, op, setup):
    path = str(tmp_path / "oauth.db")
    secret = setup(OAuthStore(path))
    ctx = mp.get_context("fork")
    q, barrier = ctx.Queue(), ctx.Barrier(8)
    procs = [ctx.Process(target=_worker, args=(path, op, secret, q, barrier))
             for _ in range(8)]
    [p.start() for p in procs]
    results = [q.get(timeout=30) for _ in procs]
    [p.join(30) for p in procs]
    assert all(p.exitcode == 0 for p in procs)
    return results

def test_cross_process_single_use_code(tmp_path):
    def setup(s):
        s.put_code("code-1", client_id="chatgpt", redirect_uri="https://cb.example/cb",
                   challenge=CHALLENGE, resource="r", subject="alice",
                   scope="tasks:read-own", exp=time.time() + 300)
        return "code-1"
    assert sum(_race(tmp_path, "code", setup)) == 1

def test_cross_process_single_use_consent(tmp_path):
    def setup(s):
        s.put_consent("nonce-1", {"client_id": "chatgpt"}, "alice", time.time() + 600)
        return "nonce-1"
    assert sum(_race(tmp_path, "consent", setup)) == 1

def test_cross_process_refresh_rotation_exactly_one(tmp_path):
    def setup(s):
        s.put_tokens("acc-1", "ref-1", "alice", "chatgpt", "r",
                     "tasks:read-own", "fam1", time.time() + 3600, time.time() + 86400)
        return "ref-1"
    assert sum(_race(tmp_path, "refresh", setup)) == 1
