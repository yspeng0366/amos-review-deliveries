"""Platform-connectivity protocol proof (non-production, isolated).

Simulates what the ChatGPT platform does when a custom MCP server is
added, over REAL TCP sockets (uvicorn hub + gateway on separate ports,
no ASGI transport, no mock hub):
  OAuth discovery -> /authorize (consent) -> /token (PKCE)
  -> MCP initialize (+instructions) -> notifications/initialized
  -> tools/list (7 tools, truthful readOnlyHint annotations)
  -> tools/call create/get/cancel -> ping -> DELETE session.
This proves our side of the wire; it does NOT prove the platform
accepts the connection (plan gate is platform-side).
"""
import base64, hashlib, os, re, socket, threading, time, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ.setdefault("AMOS_GATEWAY_WORKERS", "1")
# real-socket test: never route 127.0.0.1 through an egress proxy
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
import httpx, pytest, uvicorn
from app.api import app as hub_app
from app.gateway import Gateway

BOOT = {"x-bootstrap-token": "test-admin-token-not-a-real-secret"}
READ_TOOLS = {"amos_get_task", "amos_get_task_events", "amos_get_task_result",
              "amos_list_task_artifacts", "amos_download_artifact"}


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]; s.close(); return p


def serve(app, port):
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                         log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True); t.start()
    for _ in range(100):
        if srv.started: return srv
        time.sleep(0.05)
    raise RuntimeError("uvicorn did not start")


@pytest.fixture()
def wire(tmp_path):
    hub_port, gw_port = free_port(), free_port()
    hub_srv = serve(hub_app, hub_port)
    hub = httpx.Client(trust_env=False, base_url=f"http://127.0.0.1:{hub_port}", timeout=10)
    admin = hub.post("/admin/v1/bootstrap", headers=BOOT).json()["token"]
    cg = hub.post("/admin/v1/principals", json={"type": "chatgpt"},
                  headers={"Authorization": f"Bearer {admin}"}).json()
    issuer = f"http://127.0.0.1:{gw_port}"
    gw = Gateway(hub_base=f"http://127.0.0.1:{hub_port}",
                 resource=issuer + "/mcp", issuer=issuer,
                 clients={"chatgpt-platform": {
                     "redirect_uris": ["https://chatgpt.com/connector/oauth/callback"],
                     "type": "public"}},
                 subject_map={"chatgpt-1": {"hub_principal_id": cg.get("id", "cg"),
                                             "hub_token": cg["token"]}},
                 subject_provider=lambda req: "chatgpt-1",
                 lock_path=str(tmp_path / "gw.lock"))
    gw_srv = serve(gw.app, gw_port)
    yield {"hub": hub, "gw": httpx.Client(trust_env=False, base_url=issuer, timeout=10),
           "issuer": issuer}
    gw_srv.should_exit = True; hub_srv.should_exit = True


def oauth_token(w):
    g = w["gw"]
    prm = g.get("/.well-known/oauth-protected-resource").json()
    assert prm["resource"] == w["issuer"] + "/mcp"
    asm = g.get("/.well-known/oauth-authorization-server").json()
    assert asm["code_challenge_methods_supported"] == ["S256"]
    verifier = "platform-verifier-" + uuid.uuid4().hex
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    r = g.get("/authorize", params={
        "client_id": "chatgpt-platform", "response_type": "code",
        "redirect_uri": "https://chatgpt.com/connector/oauth/callback",
        "code_challenge": challenge, "code_challenge_method": "S256",
        "resource": w["issuer"] + "/mcp", "state": "st-1"})
    assert r.status_code == 200, r.text
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = g.post("/authorize/consent",
               data={"consent_nonce": nonce, "decision": "approve"},
               follow_redirects=False)
    assert r.status_code == 302, r.text
    loc = r.headers["location"]
    assert "state=st-1" in loc
    code = re.search(r"[?&]code=([^&]+)", loc).group(1)
    r = g.post("/token", data={
        "grant_type": "authorization_code", "code": code,
        "code_verifier": verifier, "client_id": "chatgpt-platform",
        "redirect_uri": "https://chatgpt.com/connector/oauth/callback",
        "resource": w["issuer"] + "/mcp"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def rpc(w, tok, method, params=None, sess=None, notif=False):
    h = {"Authorization": f"Bearer {tok}",
         "Accept": "application/json, text/event-stream"}
    if sess:
        h.update({"Mcp-Session-Id": sess, "MCP-Protocol-Version": "2025-06-18"})
    body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notif:
        body["id"] = 1
    return w["gw"].post("/mcp", headers=h, json=body)


def test_platform_wire_full_chain(wire):
    # unauthenticated: 401 pointing at protected-resource metadata
    r = wire["gw"].post("/mcp", json={"jsonrpc": "2.0", "id": 1,
                                      "method": "tools/list", "params": {}})
    assert r.status_code == 401
    assert "oauth-protected-resource" in r.headers.get("www-authenticate", "")
    tok = oauth_token(wire)
    # initialize like the platform (streaming HTTP, 2025-06-18)
    r = rpc(wire, tok, "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "chatgpt", "version": "test"}})
    assert r.status_code == 200, r.text
    sess = r.headers["mcp-session-id"]
    init = r.json()["result"]
    assert init["protocolVersion"] == "2025-06-18"
    assert init["serverInfo"]["name"] == "amos-gateway"
    assert "amos_create_task" in init["instructions"]
    # notifications/initialized -> 202, no body
    r = rpc(wire, tok, "notifications/initialized", sess=sess, notif=True)
    assert r.status_code == 202 and r.content == b""
    # tools/list: 7 tools, truthful annotations, real descriptions
    tools = rpc(wire, tok, "tools/list", sess=sess).json()["result"]["tools"]
    assert len(tools) == 7
    for t in tools:
        assert t["description"] != t["name"] and len(t["description"]) > 40
        assert t["annotations"]["readOnlyHint"] is (t["name"] in READ_TOOLS), t
        assert t["inputSchema"]["additionalProperties"] is False
    # tools/call: create (write) -> get (read) -> cancel (write)
    tt = "t-" + uuid.uuid4().hex[:8]
    r = rpc(wire, tok, "tools/call",
            {"name": "amos_create_task",
             "arguments": {"objective": "platform wire probe", "task_type": tt}},
            sess=sess).json()["result"]
    assert r["status"] in (200, 201) and not r["isError"], r
    tid = r["structuredContent"]["task_id"]
    r = rpc(wire, tok, "tools/call",
            {"name": "amos_get_task", "arguments": {"task_id": tid}},
            sess=sess).json()["result"]
    assert r["status"] == 200, r
    r = rpc(wire, tok, "tools/call",
            {"name": "amos_cancel_task",
             "arguments": {"task_id": tid, "reason": "probe done"}},
            sess=sess).json()["result"]
    assert r["status"] == 200, r
    # ping + session teardown
    assert rpc(wire, tok, "ping", sess=sess).json()["result"] == {}
    r = wire["gw"].delete("/mcp", headers={
        "Authorization": f"Bearer {tok}", "Mcp-Session-Id": sess,
        "MCP-Protocol-Version": "2025-06-18"})
    assert r.status_code == 204
    assert rpc(wire, tok, "tools/list", sess=sess).status_code == 404
