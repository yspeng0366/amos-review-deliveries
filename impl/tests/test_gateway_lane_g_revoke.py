"""Lane G A-REV4-1: /revoke client-bound validation."""
import base64, hashlib, re
import httpx
from fastapi.testclient import TestClient
from app.gateway import Gateway, OAuthStore

CONF_SECRET = "test-only-confidential-secret"
OTHER_SECRET = "test-only-other-secret"
CLIENTS = {"chatgpt": {"redirect_uris": ["https://cb.example/cb"], "type": "public"},
           "other": {"redirect_uris": ["https://other.example/cb"]},
           "conf": {"redirect_uris": ["https://conf.example/cb"], "type": "confidential",
                    "client_secret_hash": hashlib.sha256(CONF_SECRET.encode()).hexdigest()},
           "conf2": {"redirect_uris": ["https://conf2.example/cb"], "type": "confidential",
                     "client_secret_hash": hashlib.sha256(OTHER_SECRET.encode()).hexdigest()}}
BASIC = lambda cid, sec: {"Authorization": "Basic " + base64.b64encode(f"{cid}:{sec}".encode()).decode()}
SUBJECTS = {"alice": {"hub_principal_id": "p-alice", "hub_token": "hub-alice"}}
VERIFIER = "verifier-1234567890-abcdefghij"
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()

def make():
    g = Gateway(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})),
                store=OAuthStore(), clients=CLIENTS, subject_map=SUBJECTS,
                subject_provider=lambda req: "alice")
    return g, TestClient(g.app, follow_redirects=False)

def token(g, c, client="chatgpt", headers=None):
    uri = CLIENTS[client]["redirect_uris"][0]
    r = c.get("/authorize", params={"client_id": client, "redirect_uri": uri,
        "response_type": "code", "code_challenge": CHALLENGE,
        "code_challenge_method": "S256"})
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = c.post("/authorize/consent", data={"consent_nonce": nonce, "decision": "approve"})
    code = re.search(r"code=([^&]+)", r.headers["location"]).group(1)
    t = c.post("/token", data={"grant_type": "authorization_code", "code": code,
        "code_verifier": VERIFIER, "redirect_uri": uri, "resource": g.resource,
        "client_id": client}, headers=headers)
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

def conf_token(g, c):
    return token(g, c, "conf", headers=BASIC("conf", CONF_SECRET))

def test_confidential_missing_credentials_401_no_revoke():
    g, c = make(); tok = conf_token(g, c)
    r = c.post("/revoke", data={"token": tok["access_token"], "client_id": "conf"})
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"
    assert "basic" in r.headers.get("www-authenticate", "").lower()
    assert alive(g, tok)

def test_confidential_wrong_secret_401_no_revoke():
    g, c = make(); tok = conf_token(g, c)
    r = c.post("/revoke", data={"token": tok["access_token"], "client_id": "conf"},
               headers=BASIC("conf", "wrong"))
    assert r.status_code == 401 and alive(g, tok)

def test_confidential_forged_form_client_id_rejected():
    g, c = make(); tok = conf_token(g, c)
    # Authenticated as conf2 but form claims conf: identity must not be forged.
    r = c.post("/revoke", data={"token": tok["access_token"], "client_id": "conf"},
               headers=BASIC("conf2", OTHER_SECRET))
    assert r.status_code == 400 and alive(g, tok)

def test_confidential_correct_credentials_family_revoke():
    g, c = make(); tok = conf_token(g, c); pub = token(g, c)
    r = c.post("/revoke", data={"token": tok["refresh_token"]},
               headers=BASIC("conf", CONF_SECRET))
    assert r.status_code == 200 and not alive(g, tok) and alive(g, pub)

def test_confidential_cross_client_credentials_no_revoke_no_leak():
    g, c = make(); tok = conf_token(g, c)
    r = c.post("/revoke", data={"token": tok["access_token"]},
               headers=BASIC("conf2", OTHER_SECRET))
    assert r.status_code == 200 and alive(g, tok)  # same as unknown token
    r2 = c.post("/revoke", data={"token": "nope"}, headers=BASIC("conf2", OTHER_SECRET))
    assert (r.status_code, r.json()) == (r2.status_code, r2.json())

def test_confidential_token_endpoint_requires_auth():
    g, c = make()
    uri = CLIENTS["conf"]["redirect_uris"][0]
    r = c.get("/authorize", params={"client_id": "conf", "redirect_uri": uri,
        "response_type": "code", "code_challenge": CHALLENGE,
        "code_challenge_method": "S256"})
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = c.post("/authorize/consent", data={"consent_nonce": nonce, "decision": "approve"})
    code = re.search(r"code=([^&]+)", r.headers["location"]).group(1)
    t = c.post("/token", data={"grant_type": "authorization_code", "code": code,
        "code_verifier": VERIFIER, "redirect_uri": uri, "resource": g.resource,
        "client_id": "conf"})
    assert t.status_code == 401  # forgeable form id alone never suffices

def test_confidential_misconfig_fails_closed():
    import pytest
    with pytest.raises(ValueError):
        Gateway(clients={"bad": {"redirect_uris": [], "type": "confidential"}})


# --- G-R2-1: contradictory client config must fail closed ---
def test_explicit_public_with_secret_hash_fails_closed():
    import pytest
    h = hashlib.sha256(CONF_SECRET.encode()).hexdigest()
    with pytest.raises(ValueError):
        Gateway(clients={"bad": {"redirect_uris": [], "type": "public",
                                 "client_secret_hash": h}})

def test_explicit_public_without_hash_is_public():
    g = Gateway(clients={"pub": {"redirect_uris": [], "type": "public"}})
    assert g.clients["pub"]["type"] == "public"

def test_undeclared_type_with_hash_is_confidential_and_requires_basic():
    import copy
    clients = copy.deepcopy(CLIENTS)
    clients["conf"].pop("type")  # hash alone must imply confidential
    g = Gateway(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})),
                store=OAuthStore(), clients=clients, subject_map=SUBJECTS,
                subject_provider=lambda req: "alice")
    assert g.clients["conf"]["type"] == "confidential"
    c = TestClient(g.app, follow_redirects=False)
    tok = token(g, c, "conf", headers=BASIC("conf", CONF_SECRET))
    # /revoke without Basic: rejected, token survives
    r = c.post("/revoke", data={"token": tok["access_token"], "client_id": "conf"})
    assert r.status_code == 401 and alive(g, tok)
    # /token (refresh grant) without Basic: rejected
    r = c.post("/token", data={"grant_type": "refresh_token",
               "refresh_token": tok["refresh_token"], "client_id": "conf"})
    assert r.status_code == 401 and alive(g, tok)
