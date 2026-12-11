"""Lane F: MCP Streamable HTTP / SSE / Inspector compatibility.
Rev2 closes review F-1..F-4 (session/version enforcement, live GET
stream, SSE initialize session header, real replay assertions)."""
import base64, hashlib, json, threading, time, httpx, uvicorn
from fastapi.testclient import TestClient
from app.gateway import Gateway

def make():
    def handler(req): return httpx.Response(200, json={"ok": True})
    g = Gateway(hub_token="test-chatgpt-token", transport=httpx.MockTransport(handler))
    return g, TestClient(g.app)

def token(g):
    v = "verifier-1234567890"
    ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    code = g.issue_code("c1", "https://cb.example/cb", ch, g.resource)
    return g.exchange(code, v, "https://cb.example/cb", g.resource, "c1")["access_token"]

def rpc(c, tok, method, params=None, headers=None, mid=1):
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/json, text/event-stream"}
    h.update(headers or {})
    body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if mid is not None: body["id"] = mid
    return c.post("/mcp", headers=h, json=body)

def init(c, tok, ver="2025-06-18"):
    return rpc(c, tok, "initialize", {"protocolVersion": ver, "capabilities": {},
               "clientInfo": {"name": "inspector", "version": "0.0"}})

def test_initialize_assigns_session_and_negotiates():
    g, c = make(); tok = token(g)
    r = init(c, tok)
    assert r.status_code == 200 and r.headers.get("mcp-session-id")
    assert r.json()["result"]["protocolVersion"] == "2025-06-18"
    r2 = init(c, tok, ver="1999-01-01")
    assert r2.json()["result"]["protocolVersion"] == "2025-03-26"  # fallback offer

def test_session_enforced_and_delete_terminates():
    g, c = make(); tok = token(g)
    sid = init(c, tok).headers["mcp-session-id"]
    ok = rpc(c, tok, "tools/list", headers={"Mcp-Session-Id": sid,
             "MCP-Protocol-Version": "2025-06-18"})
    assert ok.status_code == 200 and len(ok.json()["result"]["tools"]) == 7
    assert rpc(c, tok, "tools/list", headers={"Mcp-Session-Id": "bogus",
               "MCP-Protocol-Version": "2025-06-18"}).status_code == 404
    d = c.delete("/mcp", headers={"Authorization": f"Bearer {tok}",
                 "Mcp-Session-Id": sid, "MCP-Protocol-Version": "2025-06-18"})
    assert d.status_code == 204
    assert rpc(c, tok, "tools/list", headers={"Mcp-Session-Id": sid,
               "MCP-Protocol-Version": "2025-06-18"}).status_code == 404

def test_sse_response_framing_and_replay():
    """F-4: parse the stream and assert the replayed event id + payload
    after the cursor, and absence of events at/before the cursor."""
    g, c = make(); tok = token(g)
    sid = init(c, tok).headers["mcp-session-id"]
    h = {"Mcp-Session-Id": sid, "MCP-Protocol-Version": "2025-06-18",
         "Accept": "text/event-stream"}
    r1 = rpc(c, tok, "ping", headers=h, mid=41)
    assert r1.headers["content-type"].startswith("text/event-stream")
    assert "id: 1\n" in r1.text and '"id": 41' in r1.text
    r2 = rpc(c, tok, "ping", headers=h, mid=42)
    assert "id: 2\n" in r2.text and '"id": 42' in r2.text
    with c.stream("GET", "/mcp", headers={"Authorization": f"Bearer {tok}",
            "Accept": "text/event-stream", "Mcp-Session-Id": sid,
            "MCP-Protocol-Version": "2025-06-18",
            "Last-Event-ID": "1"}) as s:
        assert s.status_code == 200
        text = ""
        for chunk in s.iter_text():
            text += chunk
            if '"id": 42' in text: break
    assert "retry:" in text  # priming first
    assert "id: 2\n" in text and "event: message" in text and '"id": 42' in text
    assert "id: 1\n" not in text and '"id": 41' not in text  # <= cursor absent

def test_notifications_202_and_accept_406():
    g, c = make(); tok = token(g)
    sid = init(c, tok).headers["mcp-session-id"]
    h = {"Mcp-Session-Id": sid, "MCP-Protocol-Version": "2025-06-18"}
    r = rpc(c, tok, "notifications/initialized", headers=h, mid=None)
    assert r.status_code == 202 and r.content == b""
    assert rpc(c, tok, "ping", headers={**h, "Accept": "text/html"}).status_code == 406
    assert c.get("/mcp", headers={"Authorization": f"Bearer {tok}",
                 "Accept": "application/json"}).status_code == 406

def test_origin_and_protocol_version_guards():
    g, c = make(); tok = token(g)
    sid = init(c, tok).headers["mcp-session-id"]
    h = {"Mcp-Session-Id": sid, "MCP-Protocol-Version": "2025-06-18"}
    assert rpc(c, tok, "ping", headers={**h, "Origin": "https://evil.example"}).status_code == 403
    assert rpc(c, tok, "ping", headers={**h, "Origin": "http://localhost:6274"}).status_code == 200
    assert rpc(c, tok, "ping", headers={"Mcp-Session-Id": sid,
               "MCP-Protocol-Version": "1999-01-01"}).status_code == 400
    assert rpc(c, tok, "ping", headers=h).status_code == 200

def test_inspector_handshake_sequence():
    """Inspector flow: initialize -> notifications/initialized -> tools/list -> tools/call."""
    g, c = make(); tok = token(g)
    sid = init(c, tok).headers["mcp-session-id"]
    h = {"Mcp-Session-Id": sid, "MCP-Protocol-Version": "2025-06-18"}
    assert rpc(c, tok, "notifications/initialized", headers=h, mid=None).status_code == 202
    tools = rpc(c, tok, "tools/list", headers=h).json()["result"]["tools"]
    assert len(tools) == 7 and all(t["inputSchema"]["additionalProperties"] is False for t in tools)
    r = rpc(c, tok, "tools/call", {"name": "amos_get_task", "arguments": {"task_id": "t1"}},
            headers=h).json()["result"]
    assert r["isError"] is False and r["structuredContent"] == {"ok": True}
    # unauthenticated stream/delete rejected
    assert c.get("/mcp", headers={"Accept": "text/event-stream"}).status_code == 401
    assert c.delete("/mcp", headers={"Mcp-Session-Id": sid}).status_code == 401


# ---- Rev2 F-1: session + negotiated version enforced on POST/GET/DELETE ----
def test_f1_missing_session_or_version_rejected():
    g, c = make(); tok = token(g)
    sid = init(c, tok).headers["mcp-session-id"]
    auth = {"Authorization": f"Bearer {tok}"}
    # POST: no session id, then session id but no version, then wrong version
    r = rpc(c, tok, "tools/list")
    assert r.status_code == 400 and r.json()["error"] == "missing_session_id"
    r = rpc(c, tok, "tools/list", headers={"Mcp-Session-Id": sid})
    assert r.status_code == 400 and r.json()["error"] == "missing_protocol_version"
    r = rpc(c, tok, "tools/list", headers={"Mcp-Session-Id": sid,
            "MCP-Protocol-Version": "2025-03-26"})  # supported but not negotiated
    assert r.status_code == 400 and r.json()["error"] == "protocol_version_mismatch"
    # GET: same contract
    sse = {**auth, "Accept": "text/event-stream"}
    assert c.get("/mcp", headers=sse).status_code == 400
    assert c.get("/mcp", headers={**sse, "Mcp-Session-Id": sid}).status_code == 400
    # DELETE: same contract, and failed DELETE must not terminate session
    assert c.delete("/mcp", headers=auth).status_code == 400
    assert c.delete("/mcp", headers={**auth, "Mcp-Session-Id": sid}).status_code == 400
    # positive: correct session + negotiated version on all three methods
    h = {"Mcp-Session-Id": sid, "MCP-Protocol-Version": "2025-06-18"}
    assert rpc(c, tok, "ping", headers=h).status_code == 200
    assert c.delete("/mcp", headers={**auth, **h}).status_code == 204

def test_f1_stateless_only_behind_explicit_compat():
    def handler(req): return httpx.Response(200, json={"ok": True})
    g = Gateway(hub_token="test-chatgpt-token",
                transport=httpx.MockTransport(handler), stateless_compat=True)
    c = TestClient(g.app); tok = token(g)
    assert rpc(c, tok, "ping").status_code == 200  # explicit opt-in only

# ---- Rev2 F-3: SSE initialize returns Mcp-Session-Id ----
def test_f3_sse_initialize_returns_session_header():
    g, c = make(); tok = token(g)
    r = rpc(c, tok, "initialize",
            {"protocolVersion": "2025-06-18", "capabilities": {},
             "clientInfo": {"name": "inspector", "version": "0.0"}},
            headers={"Accept": "text/event-stream"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    sid = r.headers.get("mcp-session-id")
    assert sid and sid in g.sessions
    assert '"protocolVersion": "2025-06-18"' in r.text
    # the returned id actually continues the session
    assert rpc(c, tok, "ping", headers={"Mcp-Session-Id": sid,
               "MCP-Protocol-Version": "2025-06-18"}).status_code == 200

# ---- Rev2 F-2: GET stream is live, not a replay snapshot ----
def test_f2_live_event_after_stream_open():
    """Real uvicorn server (ASGITransport buffers streams): open GET,
    read priming, emit afterwards, the already-open stream receives it."""
    g, c = make(); tok = token(g)
    g.heartbeat_seconds = 0.1
    server = uvicorn.Server(uvicorn.Config(g.app, host="127.0.0.1", port=0,
                                           log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True); thread.start()
    try:
        for _ in range(100):
            if server.started: break
            time.sleep(0.05)
        assert server.started
        port = server.servers[0].sockets[0].getsockname()[1]
        auth = {"Authorization": f"Bearer {tok}"}
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False) as ac:
            r = ac.post("/mcp", headers=auth, json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"}})
            sid = r.headers["mcp-session-id"]
            h = {**auth, "Accept": "text/event-stream",
                 "Mcp-Session-Id": sid, "MCP-Protocol-Version": "2025-06-18"}
            with ac.stream("GET", "/mcp", headers=h) as s:
                assert s.status_code == 200
                lines = s.iter_lines()
                assert next(lines).startswith("retry:")  # stream open
                seq = g.notify(sid, {"jsonrpc": "2.0",
                                     "method": "notifications/live_probe",
                                     "params": {"n": 7}})  # emitted after open
                seen = []
                for line in lines:
                    seen.append(line)
                    if "live_probe" in line: break
                assert f"id: {seq}" in seen
                assert any('"n": 7' in line for line in seen)
        # disconnect cleanup: subscriber removed
        for _ in range(100):
            if not g.sessions[sid]["subscribers"]: break
            time.sleep(0.05)
        assert g.sessions[sid]["subscribers"] == set()
    finally:
        server.should_exit = True; thread.join(timeout=10)
