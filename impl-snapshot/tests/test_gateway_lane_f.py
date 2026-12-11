"""Lane F: MCP Streamable HTTP / SSE / Inspector compatibility."""
import base64, hashlib, json, httpx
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
    ok = rpc(c, tok, "tools/list", headers={"Mcp-Session-Id": sid})
    assert ok.status_code == 200 and len(ok.json()["result"]["tools"]) == 7
    assert rpc(c, tok, "tools/list", headers={"Mcp-Session-Id": "bogus"}).status_code == 404
    d = c.delete("/mcp", headers={"Authorization": f"Bearer {tok}", "Mcp-Session-Id": sid})
    assert d.status_code == 204
    assert rpc(c, tok, "tools/list", headers={"Mcp-Session-Id": sid}).status_code == 404

def test_sse_response_framing_and_replay():
    g, c = make(); tok = token(g)
    sid = init(c, tok).headers["mcp-session-id"]
    r = rpc(c, tok, "ping", headers={"Mcp-Session-Id": sid, "Accept": "text/event-stream"})
    assert r.headers["content-type"].startswith("text/event-stream")
    assert "event: message" in r.text and '"result": {}' in r.text
    # GET stream with Last-Event-ID=0 replays buffered event, priming first
    with c.stream("GET", "/mcp", headers={"Authorization": f"Bearer {tok}",
            "Accept": "text/event-stream", "Mcp-Session-Id": sid,
            "Last-Event-ID": "0"}) as s:
        assert s.status_code == 200
        chunk = next(s.iter_text())
        assert "retry:" in chunk or "event: message" in chunk

def test_notifications_202_and_accept_406():
    g, c = make(); tok = token(g)
    r = rpc(c, tok, "notifications/initialized", mid=None)
    assert r.status_code == 202 and r.content == b""
    assert rpc(c, tok, "ping", headers={"Accept": "text/html"}).status_code == 406
    assert c.get("/mcp", headers={"Authorization": f"Bearer {tok}",
                 "Accept": "application/json"}).status_code == 406

def test_origin_and_protocol_version_guards():
    g, c = make(); tok = token(g)
    assert rpc(c, tok, "ping", headers={"Origin": "https://evil.example"}).status_code == 403
    assert rpc(c, tok, "ping", headers={"Origin": "http://localhost:6274"}).status_code == 200
    assert rpc(c, tok, "ping", headers={"MCP-Protocol-Version": "1999-01-01"}).status_code == 400
    assert rpc(c, tok, "ping", headers={"MCP-Protocol-Version": "2025-06-18"}).status_code == 200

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
