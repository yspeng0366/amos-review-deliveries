import base64, hashlib, re, sqlite3
import httpx, pytest
from fastapi.testclient import TestClient
from app.gateway import Gateway, OAuthStore, SCOPES

CLIENTS = {"chatgpt": {"redirect_uris": ["https://cb.example/cb"]}}
SUBJECTS = {"alice": {"hub_principal_id": "p-alice", "hub_token": "hub-alice"},
            "bob": {"hub_principal_id": "p-bob", "hub_token": "hub-bob"}}
VERIFIER = "verifier-1234567890-abcdefghij"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()

def make(store=None, subject="alice", rate=120):
    seen = []
    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"ok": True, "path": req.url.path,
                                         "auth": req.headers.get("authorization")})
    state = {"subject": subject}
    g = Gateway(transport=httpx.MockTransport(handler), store=store or OAuthStore(),
                clients=CLIENTS, subject_map=SUBJECTS,
                subject_provider=lambda req: state["subject"], rate_per_min=rate)
    return g, TestClient(g.app, follow_redirects=False), seen, state

def authorize(c, **over):
    q = {"client_id": "chatgpt", "redirect_uri": "https://cb.example/cb",
         "response_type": "code", "code_challenge": CHALLENGE,
         "code_challenge_method": "S256", "state": "st1"}
    q.update(over)
    return c.get("/authorize", params=q)

def consent_and_exchange(g, c, decision="approve"):
    r = authorize(c); assert r.status_code == 200, r.text
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = c.post("/authorize/consent", data={"consent_nonce": nonce, "decision": decision})
    return r, nonce

def full_token(g, c):
    r, _ = consent_and_exchange(g, c)
    assert r.status_code == 302 and "code=" in r.headers["location"]
    code = re.search(r"code=([^&]+)", r.headers["location"]).group(1)
    t = c.post("/token", data={"grant_type": "authorization_code", "code": code,
               "code_verifier": VERIFIER, "redirect_uri": "https://cb.example/cb",
               "resource": g.resource, "client_id": "chatgpt"})
    assert t.status_code == 200, t.text
    return t.json()

_SESS = {}
def rpc(c, tok, method, params=None, headers=None):
    h = {"Authorization": f"Bearer {tok}"}
    if method != "initialize":
        if tok not in _SESS:
            r = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 0,
                       "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18"}})
            _SESS[tok] = r.headers["mcp-session-id"]
        h.update({"Mcp-Session-Id": _SESS[tok],
                  "MCP-Protocol-Version": "2025-06-18"})
    h.update(headers or {})
    return c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1,
                                           "method": method, "params": params or {}})

def test_real_authorize_consent_flow_and_deny():
    g, c, _, _ = make()
    tok = full_token(g, c)
    assert g.validate(tok["access_token"])["subject"] == "alice"
    r, nonce = consent_and_exchange(g, c, decision="deny")
    assert "error=access_denied" in r.headers["location"]
    # consent nonce single-use
    assert c.post("/authorize/consent", data={"consent_nonce": nonce,
                  "decision": "approve"}).status_code == 400

def test_authorize_validation_and_fail_closed():
    g, c, _, state = make()
    assert authorize(c, client_id="evil").status_code == 400
    assert authorize(c, redirect_uri="https://evil.example/cb").status_code == 400
    assert authorize(c, code_challenge_method="plain").status_code == 400
    assert authorize(c, resource="https://wrong/mcp").status_code == 400
    assert authorize(c, scope="admin:all").status_code == 400
    state["subject"] = None  # no authenticated session: header cannot substitute
    r = c.get("/authorize", params={"client_id": "chatgpt",
              "redirect_uri": "https://cb.example/cb", "response_type": "code",
              "code_challenge": CHALLENGE, "code_challenge_method": "S256"},
              headers={"X-Subject": "alice", "X-Principal-Id": "p-alice"})
    assert r.status_code == 503
    state["subject"] = "mallory"  # authenticated but unmapped subject
    assert authorize(c).status_code == 503

def test_consent_bound_to_subject():
    g, c, _, state = make()
    r = authorize(c)
    nonce = re.search(r'value="([^"]+)"', r.text).group(1)
    state["subject"] = "bob"
    assert c.post("/authorize/consent", data={"consent_nonce": nonce,
                  "decision": "approve"}).status_code == 403

def test_dual_principal_isolation_and_override_stripped():
    g, c, seen, state = make()
    alice = full_token(g, c)["access_token"]
    state["subject"] = "bob"
    bob = full_token(g, c)["access_token"]
    # Alice tries to act as Bob via args + headers: hub must still see alice token
    r = rpc(c, alice, "tools/call",
            {"name": "amos_create_task", "arguments": {
                "objective": "x", "task_type": "t", "owner_principal_id": "p-bob",
                "principal_id": "p-bob", "subject": "bob", "hub_token": "hub-bob",
                "authorization": "Bearer hub-bob"}},
            headers={"X-Principal-Id": "p-bob", "X-Subject": "bob"})
    assert r.json()["result"]["structuredContent"]["auth"] == "Bearer hub-alice"
    import json as _j
    body = _j.loads(seen[-1].content)
    assert not any(k in body for k in ("owner_principal_id", "principal_id", "subject", "hub_token"))
    r = rpc(c, bob, "tools/call", {"name": "amos_get_task", "arguments": {"task_id": "t1"}})
    assert r.json()["result"]["structuredContent"]["auth"] == "Bearer hub-bob"

def test_refresh_rotation_and_reuse_revokes_family(tmp_path):
    g, c, _, _ = make()
    tok = full_token(g, c)
    r = c.post("/token", data={"grant_type": "refresh_token",
               "refresh_token": tok["refresh_token"], "client_id": "chatgpt"})
    assert r.status_code == 200; tok2 = r.json()
    assert tok2["refresh_token"] != tok["refresh_token"]
    # replay old refresh -> family revoked, newest access dies too
    assert c.post("/token", data={"grant_type": "refresh_token",
                  "refresh_token": tok["refresh_token"],
                  "client_id": "chatgpt"}).status_code == 400
    assert g.validate(tok2["access_token"]) is None

def test_persistence_across_restart_and_hash_at_rest(tmp_path):
    path = str(tmp_path / "oauth.db")
    g, c, _, _ = make(store=OAuthStore(path))
    tok = full_token(g, c)
    raw = open(path, "rb").read()
    assert tok["access_token"].encode() not in raw
    assert tok["refresh_token"].encode() not in raw
    g2, c2, _, _ = make(store=OAuthStore(path))  # restart: same store file
    assert g2.validate(tok["access_token"])["subject"] == "alice"
    g2.revoke(tok["access_token"], "chatgpt")
    g3, _, _, _ = make(store=OAuthStore(path))
    assert g3.validate(tok["access_token"]) is None  # revocation durable

def test_code_single_use_and_pkce_failure_burns_code():
    g, c, _, _ = make()
    code = g.issue_code("chatgpt", "https://cb.example/cb", CHALLENGE, g.resource, "alice")
    with pytest.raises(ValueError):
        g.exchange(code, "wrong-verifier", "https://cb.example/cb", g.resource, "chatgpt")
    with pytest.raises(ValueError):  # burned even though verifier now right
        g.exchange(code, VERIFIER, "https://cb.example/cb", g.resource, "chatgpt")

def test_mcp_adversarial():
    g, c, seen, _ = make(rate=3)
    tok = full_token(g, c)["access_token"]
    assert rpc(c, tok, "initialize").json()["result"]["serverInfo"]["name"] == "amos-gateway"
    assert rpc(c, tok, "ping").json()["result"] == {}
    assert rpc(c, tok, "admin/delete").json()["error"]["code"] == -32601
    # path injection / SSRF-ish ids never reach hub
    for bad in ("../admin", "a/b", "http://evil", "..%2fadmin", ""):
        r = rpc(c, tok, "tools/call", {"name": "amos_get_task", "arguments": {"task_id": bad}})
        assert r.json()["result"]["status"] == 422, bad
    assert not seen
    # malformed JSON + oversized body
    r = c.post("/mcp", headers={"Authorization": f"Bearer {tok}",
               "Content-Type": "application/json"}, content=b"{not json")
    assert r.json()["error"]["code"] == -32700
    r = c.post("/mcp", headers={"Authorization": f"Bearer {tok}"},
               content=b"x" * (300 * 1024))
    assert r.status_code == 413
    # non-dict arguments
    r = rpc(c, tok, "tools/call", {"name": "amos_get_task", "arguments": "t1"})
    assert r.json()["result"]["status"] == 422

def test_rate_limit_isolation():
    g, c, _, state = make(rate=1)
    alice = full_token(g, c)["access_token"]
    state["subject"] = "bob"; bob = full_token(g, c)["access_token"]
    call = {"name": "amos_get_task", "arguments": {"task_id": "t1"}}
    assert rpc(c, alice, "tools/call", call).json()["result"]["status"] == 200
    assert rpc(c, alice, "tools/call", call).json()["result"]["status"] == 429
    assert rpc(c, bob, "tools/call", call).json()["result"]["status"] == 200
