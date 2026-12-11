"""Multi-replica shared-backend proof (non-production, isolated PG).

Two Gateway instances (separate uvicorn ports, no shared memory)
backed by one PostgreSQL via app.gateway_shared.PgBackend must behave
as one gateway:
  - OAuth code issued on A exchanges on B; refresh rotates on B and
    reuse on A revokes the family everywhere;
  - MCP session initialized on A is usable on B (protocol enforced),
    events notified on B replay/stream on A, DELETE on B kills it on A;
  - tool rate limit counts across replicas (A+B hits share one budget);
  - concurrent limiter allows exactly `limit` under thread contention.
Requires AMOS_PG_TEST_URL (disposable PG, db name ends _test) or
AMOS_GW_PG_DSN; skipped otherwise.
"""
import base64, hashlib, os, socket, threading, time, uuid
os.environ.setdefault("AMOS_PEPPER_V1", "test-pepper-not-a-real-secret")
os.environ.setdefault("AMOS_GATEWAY_WORKERS", "1")
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
import httpx, pytest, uvicorn
from app.gateway import Gateway
from app.gateway_shared import PgBackend

DSN = os.environ.get("AMOS_GW_PG_DSN") or (
    os.environ.get("AMOS_PG_TEST_URL", "").replace("postgresql+psycopg://",
                                                   "postgresql://") or None)
requires_pg = pytest.mark.skipif(not DSN, reason="no disposable PG DSN")


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]; s.close(); return p


def serve(app, port):
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                         log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(100):
        if srv.started: return srv
        time.sleep(0.05)
    raise RuntimeError("uvicorn did not start")


def hub_stub(request):
    return httpx.Response(200, json={"task_id": "t-1", "status": "queued"})


@pytest.fixture()
def replicas():
    backend = PgBackend(DSN)
    with backend._conn() as c:  # disposable test DB: clean gw_* only
        for t in ("gw_codes", "gw_access", "gw_refresh", "gw_consent",
                  "gw_rate_hits", "gw_rate_keys", "gw_session_events",
                  "gw_sessions"):
            c.execute(f"DELETE FROM {t}")
    ports = [free_port(), free_port()]
    issuer = f"http://127.0.0.1:{ports[0]}"  # one logical issuer/resource
    gws, srvs, clients = [], [], []
    for port in ports:
        gw = Gateway(hub_base="http://hub.invalid", resource=issuer + "/mcp",
                     issuer=issuer, transport=httpx.MockTransport(hub_stub),
                     clients={"c1": {"redirect_uris": ["https://cb.invalid/x"],
                                     "type": "public"}},
                     subject_map={"chatgpt-1": {"hub_principal_id": "cg",
                                                 "hub_token": "hub-tok"}},
                     subject_provider=lambda req: "chatgpt-1",
                     rate_per_min=3, shared_backend=PgBackend(DSN))
        gws.append(gw); srvs.append(serve(gw.app, port))
        clients.append(httpx.Client(trust_env=False,
                                    base_url=f"http://127.0.0.1:{port}",
                                    timeout=10))
    yield {"gw": gws, "http": clients, "issuer": issuer}
    for s in srvs: s.should_exit = True


def rpc(http, tok, method, params=None, sess=None):
    h = {"Authorization": f"Bearer {tok}",
         "Accept": "application/json, text/event-stream"}
    if sess:
        h.update({"Mcp-Session-Id": sess, "MCP-Protocol-Version": "2025-06-18"})
    return http.post("/mcp", headers=h, json={
        "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


@requires_pg
def test_two_replicas_one_gateway(replicas):
    a, b = replicas["http"]; gw_a, gw_b = replicas["gw"]
    issuer = replicas["issuer"]
    # OAuth: code issued via A store, exchanged over HTTP on B.
    verifier = "v-" + uuid.uuid4().hex
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    code = gw_a.issue_code("c1", "https://cb.invalid/x", challenge,
                           issuer + "/mcp")
    r = b.post("/token", data={
        "grant_type": "authorization_code", "code": code,
        "code_verifier": verifier, "client_id": "c1",
        "redirect_uri": "https://cb.invalid/x",
        "resource": issuer + "/mcp"})
    assert r.status_code == 200, r.text
    tok, refresh = r.json()["access_token"], r.json()["refresh_token"]
    # Token minted on B validates on A (session init on A).
    r = rpc(a, tok, "initialize", {"protocolVersion": "2025-06-18"})
    assert r.status_code == 200, r.text
    sess = r.headers["mcp-session-id"]
    # Session created on A is usable on B; protocol version enforced on B.
    tools = rpc(b, tok, "tools/list", sess=sess).json()["result"]["tools"]
    assert len(tools) == 7
    # Event notified on B replays on A via Last-Event-ID.
    seq = gw_b.notify(sess, {"jsonrpc": "2.0", "method": "note", "params": {}})
    with a.stream("GET", "/mcp", headers={
            "Authorization": f"Bearer {tok}", "Accept": "text/event-stream",
            "Mcp-Session-Id": sess, "MCP-Protocol-Version": "2025-06-18",
            "Last-Event-ID": str(seq - 1)}) as resp:
        assert resp.status_code == 200
        body = ""
        for chunk in resp.iter_text():
            body += chunk
            if '"note"' in body: break
    assert f"id: {seq}" in body
    # Tool rate limit: budget 3/min shared across replicas.
    statuses = []
    for http in (a, b, a, b):
        r = rpc(http, tok, "tools/call",
                {"name": "amos_get_task", "arguments": {"task_id": "t-1"}},
                sess=sess).json()["result"]
        statuses.append(r["status"])
    assert statuses == [200, 200, 200, 429], statuses
    # Refresh rotates on B; replaying old refresh on A revokes family.
    r = b.post("/token", data={"grant_type": "refresh_token",
                               "refresh_token": refresh, "client_id": "c1"})
    assert r.status_code == 200, r.text
    tok2 = r.json()["access_token"]
    r = a.post("/token", data={"grant_type": "refresh_token",
                               "refresh_token": refresh, "client_id": "c1"})
    assert r.status_code == 400
    assert rpc(a, tok2, "tools/list", sess=sess).status_code == 401
    # DELETE on B terminates the session on A too (fresh token first).
    code = gw_b.issue_code("c1", "https://cb.invalid/x", challenge,
                           issuer + "/mcp")
    r = a.post("/token", data={
        "grant_type": "authorization_code", "code": code,
        "code_verifier": verifier, "client_id": "c1",
        "redirect_uri": "https://cb.invalid/x",
        "resource": issuer + "/mcp"})
    tok3 = r.json()["access_token"]
    r = b.delete("/mcp", headers={
        "Authorization": f"Bearer {tok3}", "Mcp-Session-Id": sess,
        "MCP-Protocol-Version": "2025-06-18"})
    assert r.status_code == 204
    assert rpc(a, tok3, "tools/list", sess=sess).status_code == 404


@requires_pg
def test_limiter_concurrent_exact():
    backend = PgBackend(DSN)
    with backend._conn() as c:
        c.execute("DELETE FROM gw_rate_hits WHERE key LIKE 'conc:%'")
        c.execute("DELETE FROM gw_rate_keys WHERE key LIKE 'conc:%'")
    lims = [PgBackend(DSN).limiter(5, namespace="conc") for _ in range(2)]
    results = []
    def hit(i):
        results.append(lims[i % 2].allow(["principal-x"]))
    threads = [threading.Thread(target=hit, args=(i,)) for i in range(20)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert results.count(True) == 5, results


def _seed_namespace(backend, ns, n):
    with backend._conn() as c:
        c.execute("DELETE FROM gw_rate_hits WHERE key LIKE %s", (ns + ":%",))
        c.execute("DELETE FROM gw_rate_keys WHERE key LIKE %s", (ns + ":%",))
    lim = PgBackend(DSN).limiter(100, max_keys=1000, namespace=ns)
    for i in range(n):
        assert lim.allow([f"seed-{i}"])


def _ns_counts(backend, ns):
    with backend._conn() as c:
        keys = c.execute(
            "SELECT count(*) AS n FROM gw_rate_keys WHERE key LIKE %s",
            (ns + ":%",)).fetchone()["n"]
        hits = c.execute(
            "SELECT count(*) AS n FROM gw_rate_hits WHERE key LIKE %s",
            (ns + ":%",)).fetchone()["n"]
    return keys, hits


@requires_pg
def test_limiter_capacity_race_distinct_new_keys():
    # MR-R1-1: namespace at max_keys-1, two independent limiter
    # instances (separate PG connections) race distinct new keys for
    # the last slot: exactly one wins, total never exceeds max_keys.
    backend = PgBackend(DSN)
    ns, max_keys = "caprace", 8
    _seed_namespace(backend, ns, max_keys - 1)
    lims = [PgBackend(DSN).limiter(100, max_keys=max_keys, namespace=ns)
            for _ in range(2)]
    barrier = threading.Barrier(2)
    results = {}
    def hit(i):
        barrier.wait(timeout=10)
        results[i] = lims[i].allow([f"contender-{i}"])
    threads = [threading.Thread(target=hit, args=(i,)) for i in range(2)]
    [t.start() for t in threads]; [t.join(timeout=30) for t in threads]
    assert sorted(results.values()) == [False, True], results
    keys, hits = _ns_counts(backend, ns)
    assert keys == max_keys, (keys, hits)
    assert hits == max_keys, (keys, hits)  # seeds + exactly one winner


@requires_pg
def test_limiter_capacity_race_multikey_no_partial():
    # MR-R1-1: mixed multi-key requests race for the last slot.
    # Each request needs 1 new key (plus one existing seed key);
    # exactly one succeeds all-or-nothing, the loser leaves no
    # partial key or hit behind.
    backend = PgBackend(DSN)
    ns, max_keys = "capmix", 8
    _seed_namespace(backend, ns, max_keys - 1)
    lims = [PgBackend(DSN).limiter(100, max_keys=max_keys, namespace=ns)
            for _ in range(2)]
    barrier = threading.Barrier(2)
    results = {}
    def hit(i):
        barrier.wait(timeout=10)
        results[i] = lims[i].allow(["seed-0", f"mix-new-{i}"])
    threads = [threading.Thread(target=hit, args=(i,)) for i in range(2)]
    [t.start() for t in threads]; [t.join(timeout=30) for t in threads]
    assert sorted(results.values()) == [False, True], results
    keys, hits = _ns_counts(backend, ns)
    assert keys == max_keys, (keys, hits)
    # seeds (7 hits) + winner's 2 hits; loser contributed nothing.
    assert hits == (max_keys - 1) + 2, (keys, hits)
    loser = [i for i, ok in results.items() if not ok][0]
    with backend._conn() as c:
        n = c.execute(
            "SELECT count(*) AS n FROM gw_rate_keys WHERE key LIKE %s",
            (f"{ns}:%mix-new-{loser}%",)).fetchone()["n"]
    assert n == 0
