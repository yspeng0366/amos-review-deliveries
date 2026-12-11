import base64, hashlib, httpx, pytest
from fastapi.testclient import TestClient
from app.gateway import Gateway, TOOLS

def make():
    seen=[]
    def handler(req):
        seen.append((req.method, req.url.path, req.headers.get("authorization")))
        if req.url.path.endswith("/download"): return httpx.Response(200, content=b"hello")
        return httpx.Response(200, json={"ok": True, "path": req.url.path})
    g = Gateway(hub_token="test-chatgpt-token", transport=httpx.MockTransport(handler))
    return g, TestClient(g.app), seen

def token(g):
    v="verifier-1234567890"
    ch=base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    code=g.issue_code("c1","https://cb.example/cb",ch,g.resource)
    return g.exchange(code,v,"https://cb.example/cb",g.resource,"c1")["access_token"]

_SESS={}
def rpc(c,tok,method,params=None):
    h={"Authorization":f"Bearer {tok}"}
    if method!="initialize" and not tok.startswith("amos_admin_"):
        if tok not in _SESS:
            r=c.post("/mcp",headers=h,json={"jsonrpc":"2.0","id":0,"method":"initialize",
                     "params":{"protocolVersion":"2025-06-18"}})
            _SESS[tok]=r.headers["mcp-session-id"]
        h.update({"Mcp-Session-Id":_SESS[tok],"MCP-Protocol-Version":"2025-06-18"})
    return c.post("/mcp",headers=h,
                  json={"jsonrpc":"2.0","id":1,"method":method,"params":params or {}})

def test_discovery_and_pkce():
    g,c,_=make()
    assert c.get("/.well-known/oauth-protected-resource").json()["resource"]==g.resource
    asm=c.get("/.well-known/oauth-authorization-server").json()
    assert asm["code_challenge_methods_supported"]==["S256"]
    tok=token(g); assert g.validate(tok)["principal"]=="chatgpt-1"
    g.revoke(tok, "c1"); assert g.validate(tok) is None
    with pytest.raises(ValueError): g.issue_code("c","https://cb","x","https://wrong/mcp")

def test_seven_tools_only_and_admin_rejected():
    g,c,seen=make(); tok=token(g)
    tools=rpc(c,tok,"tools/list").json()["result"]["tools"]
    assert [t["name"] for t in tools]==list(TOOLS) and len(tools)==7
    r=rpc(c,tok,"tools/call",{"name":"shell_exec","arguments":{}}).json()
    assert r["result"]["status"]==404 and not seen
    assert rpc(c,"amos_admin_secret","tools/list").status_code==403
    assert c.post("/mcp",json={}).status_code==401

def test_all_tools_forward_to_hub():
    g,c,seen=make(); tok=token(g)
    args={"amos_create_task":{"objective":"x","task_type":"t"},
          "amos_download_artifact":{"artifact_id":"a1"}}
    for name in TOOLS:
        a=args.get(name,{"task_id":"t1"})
        r=rpc(c,tok,"tools/call",{"name":name,"arguments":a}).json()["result"]
        assert r["status"]==200, (name,r)
    assert len(seen)==7 and all(s[2]=="Bearer test-chatgpt-token" for s in seen)
    assert not any("/admin" in s[1] for s in seen)
