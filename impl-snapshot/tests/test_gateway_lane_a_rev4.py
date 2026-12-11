"""Lane A Rev4: refresh lifecycle atomicity (A-REV3-1) + family revocation
(A-REV3-2). Concurrent duplicate refresh presentations are real multi-process
POST /token calls against one shared SQLite store file."""
import base64, hashlib, multiprocessing as mp, re
import httpx
from fastapi.testclient import TestClient
from app.gateway import Gateway, OAuthStore

CLIENTS = {"chatgpt": {"redirect_uris": ["https://cb.example/cb"]}}
SUBJECTS = {"alice": {"hub_principal_id": "p-alice", "hub_token": "hub-alice"}}
VERIFIER = "verifier-1234567890-abcdefghij"
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()

def make(store=None, lock_path=None):
    def handler(req):
        return httpx.Response(200, json={"ok": True})
    g = Gateway(transport=httpx.MockTransport(handler), store=store or OAuthStore(),
                clients=CLIENTS, subject_map=SUBJECTS,
                subject_provider=lambda req: "alice", lock_path=lock_path)
    return g, TestClient(g.app, follow_redirects=False)

def full_token(g, c):
    r = c.get("/authorize", params={
        "client_id": "chatgpt", "redirect_uri": "https://cb.example/cb",
        "response_type": "code", "code_challenge": CHALLENGE,
        "code_challenge_method": "S256"})
    assert r.status_code == 200, r.text
    nonce = re.search(r'name="consent_nonce" value="([^"]+)"', r.text).group(1)
    r = c.post("/authorize/consent", data={"consent_nonce": nonce, "decision": "approve"})
    code = re.search(r"code=([^&]+)", r.headers["location"]).group(1)
    t = c.post("/token", data={"grant_type": "authorization_code", "code": code,
               "code_verifier": VERIFIER, "redirect_uri": "https://cb.example/cb",
               "resource": g.resource, "client_id": "chatgpt"})
    assert t.status_code == 200, t.text
    return t.json()

def refresh(c, tok, client_id="chatgpt"):
    return c.post("/token", data={"grant_type": "refresh_token",
                                  "refresh_token": tok, "client_id": client_id})

# ---- A-REV3-1: concurrent duplicate refresh, end to end ----
def _refresh_worker(db_path, refresh_token, barrier, q, lock_path):
    # Audit Rev4: forked workers may not inherit the parent's
    # singleton lock; each store-concurrency worker gets its own
    # lock file (this test targets OAuthStore atomicity, not the
    # gateway singleton, which test_gateway_audit_fixes covers).
    g, c = make(OAuthStore(db_path), lock_path=lock_path)
    barrier.wait()
    r = refresh(c, refresh_token)
    q.put((r.status_code, r.json()))

def test_concurrent_duplicate_refresh_one_winner_family_dead(tmp_path):
    db = str(tmp_path / "oauth.db")
    g, c = make(OAuthStore(db))
    tok = full_token(g, c)
    n = 8
    ctx = mp.get_context("fork")
    barrier, q = ctx.Barrier(n), ctx.Queue()
    procs = [ctx.Process(target=_refresh_worker,
                         args=(db, tok["refresh_token"], barrier, q,
                               str(tmp_path / f"worker-{i}.lock")))
             for i in range(n)]
    for p in procs: p.start()
    results = [q.get(timeout=60) for _ in range(n)]
    for p in procs: p.join(timeout=60)
    wins = [body for code, body in results if code == 200]
    assert len(wins) == 1, results          # exactly one success
    assert all(code == 400 for code, _ in results if code != 200)
    # Replay was detected, so the whole family is dead afterwards --
    # including the winner's replacement pair (no late-insert live token).
    assert g.validate(tok["access_token"]) is None
    assert g.validate(wins[0]["access_token"]) is None
    assert refresh(c, wins[0]["refresh_token"]).status_code == 400
    assert refresh(c, tok["refresh_token"]).status_code == 400

def test_sequential_refresh_then_replay_kills_replacements():
    g, c = make()
    tok = full_token(g, c)
    r = refresh(c, tok["refresh_token"]); assert r.status_code == 200
    new = r.json()
    assert g.validate(new["access_token"]) is not None
    assert refresh(c, tok["refresh_token"]).status_code == 400  # replay
    assert g.validate(new["access_token"]) is None
    assert refresh(c, new["refresh_token"]).status_code == 400

def test_wrong_client_refresh_does_not_burn_or_revoke():
    g, c = make()
    tok = full_token(g, c)
    assert refresh(c, tok["refresh_token"], client_id="evil").status_code == 400
    assert g.validate(tok["access_token"]) is not None
    assert refresh(c, tok["refresh_token"]).status_code == 200

# ---- A-REV3-2: /revoke family linkage (RFC 7009) ----
def test_revoke_access_kills_refresh_no_resurrection():
    g, c = make()
    tok = full_token(g, c)
    r = c.post("/revoke", data={"token": tok["access_token"], "client_id": "chatgpt"})
    assert r.status_code == 200
    assert g.validate(tok["access_token"]) is None
    assert refresh(c, tok["refresh_token"]).status_code == 400

def test_revoke_refresh_kills_access():
    g, c = make()
    tok = full_token(g, c)
    # rotate once so family holds two access + two refresh rows
    new = refresh(c, tok["refresh_token"]).json()
    r = c.post("/revoke", data={"token": new["refresh_token"], "client_id": "chatgpt"})
    assert r.status_code == 200
    assert g.validate(new["access_token"]) is None
    assert g.validate(tok["access_token"]) is None
    assert refresh(c, new["refresh_token"]).status_code == 400

def test_revoke_idempotent_unknown_and_family_scoped():
    g, c = make()
    a, b = full_token(g, c), full_token(g, c)
    for _ in range(2):
        assert c.post("/revoke", data={"token": a["access_token"], "client_id": "chatgpt"}).status_code == 200
    assert c.post("/revoke", data={"token": "no-such-token", "client_id": "chatgpt"}).status_code == 200
    assert c.post("/revoke", data={"token": "", "client_id": "chatgpt"}).status_code == 200
    # other family untouched
    assert g.validate(b["access_token"]) is not None
    assert refresh(c, b["refresh_token"]).status_code == 200

def test_refresh_atomic_insert_failure_rolls_back_consumption():
    # Deterministic atomicity proof: replacement insert collides -> whole
    # transaction rolls back, old token neither consumed nor family revoked.
    import sqlite3, time as _t
    import pytest
    g, c = make()
    tok, other = full_token(g, c), full_token(g, c)
    with pytest.raises(sqlite3.IntegrityError):
        g.store.refresh_atomic(tok["refresh_token"], "chatgpt",
                               "cand-access", other["refresh_token"],
                               _t.time() + 3600, _t.time() + 86400)
    assert g.validate(tok["access_token"]) is not None
    assert refresh(c, tok["refresh_token"]).status_code == 200
