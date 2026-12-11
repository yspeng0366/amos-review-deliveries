"""Lane A: isolated MCP Gateway + OAuth 2.1 skeleton (non-production).

Seven-tool whitelist only. No ADMIN, no arbitrary HTTP/shell/db/file tools.
Hub remains sole authorization decision point; gateway forwards with the
minimal ChatGPT service identity supplied via env/secret_ref at deploy time.
"""
import base64, hashlib, secrets, time, uuid
from collections import defaultdict, deque
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

TOOLS = {
 "amos_create_task": ("POST", "/chatgpt/v1/tasks", 15, ["objective","task_type"]),
 "amos_get_task": ("GET", "/chatgpt/v1/tasks/{task_id}", 10, ["task_id"]),
 "amos_get_task_events": ("GET", "/chatgpt/v1/tasks/{task_id}/events", 10, ["task_id"]),
 "amos_get_task_result": ("GET", "/chatgpt/v1/tasks/{task_id}/result", 10, ["task_id"]),
 "amos_list_task_artifacts": ("GET", "/chatgpt/v1/tasks/{task_id}/artifacts", 10, ["task_id"]),
 "amos_download_artifact": ("GET", "/chatgpt/v1/artifacts/{artifact_id}/download", 30, ["artifact_id"]),
 "amos_cancel_task": ("POST", "/chatgpt/v1/tasks/{task_id}/cancel", 10, ["task_id"]),
}
SCOPES = "tasks:create tasks:read-own tasks:cancel-own artifacts:read-own"

class Gateway:
    def __init__(self, hub_base="http://127.0.0.1:8080", hub_token="", resource="https://gateway.invalid/mcp",
                 issuer="https://gateway.invalid", transport=None, rate_per_min=120):
        self.hub_base, self.hub_token, self.resource, self.issuer = hub_base, hub_token, resource, issuer
        self.transport, self.rate = transport, rate_per_min
        self.codes, self.tokens, self.revoked, self.hits = {}, {}, set(), defaultdict(deque)
        self.app = FastAPI(title="amos-gateway")
        self._routes()

    # --- OAuth 2.1 skeleton (in-memory; production needs durable store) ---
    def issue_code(self, client_id, redirect_uri, code_challenge, resource, principal="chatgpt-1"):
        if resource != self.resource: raise ValueError("invalid_target")
        code = secrets.token_urlsafe(32)
        self.codes[code] = dict(client_id=client_id, redirect_uri=redirect_uri,
            challenge=code_challenge, resource=resource, principal=principal, exp=time.time()+300)
        return code

    def exchange(self, code, verifier, redirect_uri, resource):
        c = self.codes.pop(code, None)
        if not c or c["exp"] < time.time() or c["redirect_uri"] != redirect_uri or resource != c["resource"]:
            raise ValueError("invalid_grant")
        digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        if not secrets.compare_digest(digest, c["challenge"]): raise ValueError("invalid_grant")
        tok = secrets.token_urlsafe(32)
        self.tokens[tok] = dict(principal=c["principal"], aud=self.resource, exp=time.time()+3600, scope=SCOPES)
        return {"access_token": tok, "token_type": "Bearer", "expires_in": 3600, "scope": SCOPES}

    def validate(self, tok):
        t = self.tokens.get(tok)
        if not t or tok in self.revoked or t["exp"] < time.time() or t["aud"] != self.resource:
            return None
        return t

    def revoke(self, tok): self.revoked.add(tok)

    def _rate_ok(self, principal):
        now, q = time.time(), self.hits[principal]
        while q and q[0] < now-60: q.popleft()
        if len(q) >= self.rate: return False
        q.append(now); return True

    async def call_tool(self, name, args, principal):
        if name not in TOOLS: return 404, {"error": "tool_not_found"}
        method, path, timeout, required = TOOLS[name]
        if any(not args.get(k) for k in required): return 422, {"error": "missing_required"}
        if not self._rate_ok(principal): return 429, {"error": "rate_limited"}
        url = self.hub_base + path.format(**{k: args[k] for k in ("task_id","artifact_id") if k in args})
        params = {k: args[k] for k in ("limit","cursor") if k in args}
        body = {k: v for k, v in args.items() if k not in ("task_id","artifact_id","limit","cursor")}
        headers = {"Authorization": f"Bearer {self.hub_token}", "X-Correlation-Id": str(uuid.uuid4())}
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=timeout) as cli:
                r = await cli.request(method, url, params=params, json=body or None, headers=headers)
        except httpx.TimeoutException:
            return 504, {"error": "gateway_timeout", "hint": "amos_get_task"}
        if r.headers.get("content-type","").startswith("application/json"):
            return r.status_code, r.json()
        return r.status_code, {"content_base64": base64.b64encode(r.content).decode(),
                                "sha256": hashlib.sha256(r.content).hexdigest()}

    def _routes(self):
        app = self.app
        @app.get("/.well-known/oauth-protected-resource")
        async def prm(): return {"resource": self.resource, "authorization_servers": [self.issuer],
                                  "scopes_supported": SCOPES.split(), "bearer_methods_supported": ["header"]}
        @app.get("/.well-known/oauth-authorization-server")
        async def asm(): return {"issuer": self.issuer, "authorization_endpoint": self.issuer+"/authorize",
            "token_endpoint": self.issuer+"/token", "revocation_endpoint": self.issuer+"/revoke",
            "code_challenge_methods_supported": ["S256"], "grant_types_supported": ["authorization_code"],
            "response_types_supported": ["code"], "scopes_supported": SCOPES.split()}
        @app.post("/token")
        async def token(req: Request):
            f = await req.form()
            try: return self.exchange(f.get("code",""), f.get("code_verifier",""),
                                       f.get("redirect_uri",""), f.get("resource",""))
            except ValueError as e: return JSONResponse({"error": str(e)}, 400)
        @app.post("/revoke")
        async def revoke(req: Request):
            f = await req.form(); self.revoke(f.get("token","")); return {}
        @app.post("/mcp")
        async def mcp(req: Request):
            auth = req.headers.get("authorization","")
            tok = auth[7:] if auth.startswith("Bearer ") else ""
            # ADMIN credentials must never transit the gateway (ST-09)
            if tok.startswith("amos_admin_"): return JSONResponse({"error":"admin_token_rejected"}, 403)
            ident = self.validate(tok)
            if not ident:
                return JSONResponse({"error":"invalid_token"}, 401,
                    headers={"WWW-Authenticate": f'Bearer resource_metadata="{self.issuer}/.well-known/oauth-protected-resource"'})
            msg = await req.json(); method, mid = msg.get("method"), msg.get("id")
            def result(r): return {"jsonrpc":"2.0","id":mid,"result":r}
            if method == "initialize":
                return result({"protocolVersion":"2025-03-26","capabilities":{"tools":{}},
                               "serverInfo":{"name":"amos-gateway","version":"0.1.0"}})
            if method == "tools/list":
                return result({"tools":[{"name":n,"description":n,
                    "inputSchema":{"type":"object","required":req_,"additionalProperties":True}}
                    for n,(_,_,_,req_) in TOOLS.items()]})
            if method == "tools/call":
                p = msg.get("params",{})
                status, payload = await self.call_tool(p.get("name",""), p.get("arguments") or {}, ident["principal"])
                return result({"isError": status >= 400, "status": status,
                               "content":[{"type":"text","text":str(payload)}], "structuredContent": payload})
            return {"jsonrpc":"2.0","id":mid,"error":{"code":-32601,"message":"method_not_found"}}

def create_app(**kw): return Gateway(**kw).app
