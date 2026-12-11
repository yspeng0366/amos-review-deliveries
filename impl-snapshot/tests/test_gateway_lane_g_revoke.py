"""Lane G A-REV4-1: /revoke client-bound validation."""
import base64, hashlib, re
import httpx
from fastapi.testclient import TestClient
from app.gateway import Gateway, OAuthStore

CLIENTS = {"chatgpt": {"redirect_uris": ["https://cb.example/cb"]},
           "other": {"redirect_uris": ["https://other.example/cb"]}}
SUBJECTS = {"alice": {"hub_principal_id": "p-alice", "hub_token": "hub-alice"}}
VERIFIER = "verifier-1234567890-abcdefghij"
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()

def make():
    g = Gateway(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})),
                store=OAuthStore(), clients=CLIENTS, subject_map=SUBJECTS,
                subject_provider=lambda req: "alice")
    return g, TestClient(g.app, follow_redirects=False)

def token(g, c, client="chatgpt"):
    uri = CLIENTS[client]["redirect_uris"][0]
    r = c.get("/authorize", params={"client_id": client, "redirect_uri": uri,
        "response_type": "code", "code_challenge": CHALLENGE,
        "code_challenge_method": "S256"})
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = c.post("/authorize/consent", data={"consent_nonce": nonce, "decision": "approve"})
    code = re.search(r"code=([^&]+)", r.headers["location"]).group(1)
    t = c.post("/token", data={"grant_type": "authorization_code", "code": code,
        "code_verifier": VERIFIER, "redirect_uri": uri, "resource": g.resource,
        "client_id": client})
    assert t.status_code == 200, t.text
    return t.json()

def alive(g, tok): return g.validate(tok["access_token"]) is not None

def test_missing_client_id_400_no_revoke():
    g, c = make(); tok = token(g, c)
    r = c.post("/revoke", data={"token": tok["access_token"]})
    assert r.status_code == 400 and r.json()["error"] == "invalid_client"
    assert alive(g, tok)

def test_wrong_client_no_revoke_no_leak():
    g, c = make(); tok = token(g, c)
    r = c.post("/revoke", data={"token": tok["access_token"], "client_id": "other"})
    assert r.status_code == 200  # same as unknown token: no ownership oracle
    assert alive(g, tok)
    r2 = c.post("/revoke", data={"token": "nope", "client_id": "other"})
    assert (r.status_code, r.json()) == (r2.status_code, r2.json())

def test_cross_client_isolation_and_owner_family_revoke():
    g, c = make(); a = token(g, c, "chatgpt"); b = token(g, c, "other")
    c.post("/revoke", data={"token": a["refresh_token"], "client_id": "other"})
    assert alive(g, a) and alive(g, b)
    r = c.post("/revoke", data={"token": a["refresh_token"], "client_id": "chatgpt"})
    assert r.status_code == 200 and not alive(g, a) and alive(g, b)
