"""Shared (cross-host) backend for the MCP Gateway: PostgreSQL.

Multi-replica prerequisite (non-production, isolated): the Gateway's
three pieces of process-local state move to one shared PostgreSQL so
N gateway replicas on different hosts behave as one:

1. OAuth state (codes/access/refresh/consent) — PgOAuthStore, same
   interface and semantics as gateway.OAuthStore (hashes only,
   single-use consume, refresh rotation + reuse family revocation,
   client-bound revoke), atomic via row locks / DELETE..RETURNING.
2. Rate limiting — PgSlidingWindow, same allow(keys) contract as
   BoundedSlidingWindow (all-or-nothing multi-key, bounded key space,
   fail-closed on new keys when full), atomic via a namespace
   advisory transaction lock (capacity gate) plus per-key advisory
   transaction locks. A hit recorded by replica A counts on replica B.
3. MCP sessions + event buffer — PgSessionStore: session row
   (principal/protocol/seq) and a bounded event ring in PG, so a
   session created on replica A is usable on replica B and
   Last-Event-ID replay works cross-replica. Live SSE subscribers
   remain process-local (a socket cannot move); the GET stream polls
   the shared event table, so events emitted on any replica reach a
   stream held by any other replica within the poll interval.

Free-first: reuses the Hub's existing PostgreSQL (no Redis, no new
service). Tables are prefixed gw_ and created IF NOT EXISTS; this
module never touches Hub tables. Nothing here is production-deployed;
wiring a real deployment to it remains behind the deploy gate.
"""
import hashlib, json, time

import psycopg
from psycopg.rows import dict_row


def _h(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


DDL = """
CREATE TABLE IF NOT EXISTS gw_codes(hash TEXT PRIMARY KEY, client_id TEXT,
  redirect_uri TEXT, challenge TEXT, resource TEXT, subject TEXT,
  scope TEXT, exp DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS gw_access(hash TEXT PRIMARY KEY, subject TEXT,
  client_id TEXT, aud TEXT, scope TEXT, family TEXT,
  exp DOUBLE PRECISION, revoked INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS gw_refresh(hash TEXT PRIMARY KEY, subject TEXT,
  client_id TEXT, aud TEXT, scope TEXT, family TEXT,
  exp DOUBLE PRECISION, used INT DEFAULT 0, revoked INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS gw_consent(hash TEXT PRIMARY KEY, params TEXT,
  subject TEXT, exp DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS gw_rate_keys(key TEXT PRIMARY KEY,
  last_ts DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS gw_rate_hits(key TEXT, ts DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS gw_rate_hits_key_ts ON gw_rate_hits(key, ts);
CREATE TABLE IF NOT EXISTS gw_sessions(sid TEXT PRIMARY KEY, principal TEXT,
  protocol TEXT, seq BIGINT DEFAULT 0, created DOUBLE PRECISION,
  expires DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS gw_session_events(sid TEXT, seq BIGINT,
  payload JSONB, PRIMARY KEY(sid, seq));
"""


class PgBackend:
    """One shared PG database for all gateway replicas."""

    def __init__(self, dsn):
        self.dsn = dsn
        with self._conn() as c:
            # Concurrent replica startup: CREATE TABLE IF NOT EXISTS
            # is not race-free in PG (duplicate pg_type key), so
            # serialize DDL across replicas with an advisory xact
            # lock; late starters then see existing tables and no-op.
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                      ("amos_gw_ddl",))
            c.execute(DDL)

    def _conn(self):
        return psycopg.connect(self.dsn, row_factory=dict_row,
                               connect_timeout=10)

    def oauth_store(self):
        return PgOAuthStore(self)

    def limiter(self, limit, max_keys=4096, window=60, namespace="tool"):
        return PgSlidingWindow(self, limit, max_keys, window, namespace)

    def sessions(self, ttl_seconds=86400):
        return PgSessionStore(self, ttl_seconds)


class PgOAuthStore:
    """Drop-in replacement for gateway.OAuthStore on shared PG."""

    def __init__(self, backend):
        self.b = backend

    def cleanup(self, now=None):
        now = now or time.time()
        with self.b._conn() as c:
            for t in ("gw_codes", "gw_access", "gw_refresh", "gw_consent"):
                c.execute(f"DELETE FROM {t} WHERE exp<%s", (now,))

    def put_code(self, code, **kw):
        with self.b._conn() as c:
            c.execute("INSERT INTO gw_codes VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                      (_h(code), kw["client_id"], kw["redirect_uri"],
                       kw["challenge"], kw["resource"], kw["subject"],
                       kw["scope"], kw["exp"]))

    def pop_code(self, code):
        # Atomic single-use consume across replicas.
        with self.b._conn() as c:
            row = c.execute(
                "DELETE FROM gw_codes WHERE hash=%s RETURNING *",
                (_h(code),)).fetchone()
        return row

    def put_tokens(self, access, refresh, subject, client_id, aud, scope,
                   family, aexp, rexp):
        with self.b._conn() as c:
            c.execute("INSERT INTO gw_access VALUES (%s,%s,%s,%s,%s,%s,%s,0)",
                      (_h(access), subject, client_id, aud, scope, family, aexp))
            c.execute("INSERT INTO gw_refresh VALUES (%s,%s,%s,%s,%s,%s,%s,0,0)",
                      (_h(refresh), subject, client_id, aud, scope, family, rexp))

    def get_access(self, tok):
        with self.b._conn() as c:
            return c.execute("SELECT * FROM gw_access WHERE hash=%s",
                             (_h(tok),)).fetchone()

    def peek_refresh(self, refresh):
        with self.b._conn() as c:
            return c.execute("SELECT * FROM gw_refresh WHERE hash=%s",
                             (_h(refresh),)).fetchone()

    def rotate_refresh(self, refresh):
        with self.b._conn() as c:
            row = c.execute(
                "SELECT * FROM gw_refresh WHERE hash=%s FOR UPDATE",
                (_h(refresh),)).fetchone()
            if not row:
                return None
            if row["used"] or row["revoked"]:
                c.execute("UPDATE gw_refresh SET revoked=1 WHERE family=%s",
                          (row["family"],))
                c.execute("UPDATE gw_access SET revoked=1 WHERE family=%s",
                          (row["family"],))
                return {"reuse": True}
            cur = c.execute(
                "UPDATE gw_refresh SET used=1 WHERE hash=%s AND used=0 "
                "AND revoked=0", (_h(refresh),))
            assert cur.rowcount == 1
            return row

    def refresh_atomic(self, refresh, client_id, new_access, new_refresh,
                       aexp, rexp):
        """Same contract as OAuthStore.refresh_atomic; the FOR UPDATE row
        lock serializes concurrent presentations across replicas."""
        with self.b._conn() as c:
            row = c.execute(
                "SELECT * FROM gw_refresh WHERE hash=%s FOR UPDATE",
                (_h(refresh),)).fetchone()
            if not row:
                return ("unknown", None)
            if client_id != row["client_id"]:
                return ("client_mismatch", None)
            if row["used"] or row["revoked"]:
                c.execute("UPDATE gw_refresh SET revoked=1 WHERE family=%s",
                          (row["family"],))
                c.execute("UPDATE gw_access SET revoked=1 WHERE family=%s",
                          (row["family"],))
                return ("reuse", None)
            if row["exp"] < time.time():
                return ("expired", None)
            cur = c.execute(
                "UPDATE gw_refresh SET used=1 WHERE hash=%s AND used=0 "
                "AND revoked=0", (_h(refresh),))
            assert cur.rowcount == 1
            c.execute("INSERT INTO gw_access VALUES (%s,%s,%s,%s,%s,%s,%s,0)",
                      (_h(new_access), row["subject"], row["client_id"],
                       row["aud"], row["scope"], row["family"], aexp))
            c.execute("INSERT INTO gw_refresh VALUES (%s,%s,%s,%s,%s,%s,%s,0,0)",
                      (_h(new_refresh), row["subject"], row["client_id"],
                       row["aud"], row["scope"], row["family"], rexp))
            return ("ok", row)

    def revoke(self, tok, client_id=None):
        if not client_id:
            return False
        with self.b._conn() as c:
            row = c.execute(
                "SELECT family, client_id FROM gw_access WHERE hash=%s "
                "UNION SELECT family, client_id FROM gw_refresh WHERE hash=%s",
                (_h(tok), _h(tok))).fetchone()
            if not row or row["client_id"] != client_id:
                return False
            c.execute("UPDATE gw_access SET revoked=1 WHERE family=%s",
                      (row["family"],))
            c.execute("UPDATE gw_refresh SET revoked=1 WHERE family=%s",
                      (row["family"],))
            return True

    def put_consent(self, nonce, params, subject, exp):
        with self.b._conn() as c:
            c.execute("INSERT INTO gw_consent VALUES (%s,%s,%s,%s)",
                      (_h(nonce), json.dumps(params), subject, exp))

    def pop_consent(self, nonce):
        with self.b._conn() as c:
            return c.execute(
                "DELETE FROM gw_consent WHERE hash=%s RETURNING *",
                (_h(nonce),)).fetchone()


class PgSlidingWindow:
    """Shared sliding-window limiter; same allow() contract as
    BoundedSlidingWindow. namespace separates tool vs oauth limiters
    sharing one table set."""

    def __init__(self, backend, limit, max_keys=4096, window=60,
                 namespace="tool"):
        if limit < 1 or max_keys < 1:
            raise ValueError("limiter limit/max_keys must be >= 1")
        self.b, self.limit = backend, limit
        self.max_keys, self.window = max_keys, window
        self.ns = namespace

    def _key(self, k):
        return self.ns + ":" + json.dumps(k, default=str, sort_keys=True)

    @property
    def hits(self):
        # Inspection view (bounded): key -> hit count in window.
        now = time.time()
        with self.b._conn() as c:
            rows = c.execute(
                "SELECT key, count(*) AS n FROM gw_rate_hits "
                "WHERE key LIKE %s AND ts>=%s GROUP BY key LIMIT %s",
                (self.ns + ":%", now - self.window, self.max_keys)).fetchall()
        return {r["key"]: r["n"] for r in rows}

    def allow(self, keys, now=None):
        now = time.time() if now is None else now
        keys = [self._key(k) for k in dict.fromkeys(keys)]
        with self.b._conn() as c:
            # Namespace capacity gate first (MR-R1-1): max_keys is a
            # namespace-global bound, so capacity check + new-key
            # allocation must serialize across replicas even when
            # concurrent requests carry disjoint new keys. Every
            # allow() in this namespace takes this lock before any
            # key lock, so lock order is uniform (no deadlock).
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                      ("gw_rate_ns:" + self.ns,))
            # Serialize per key across replicas (sorted: no deadlock).
            for k in sorted(keys):
                c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (k,))
            # Prune expired keys/hits for this namespace.
            c.execute("DELETE FROM gw_rate_hits WHERE key LIKE %s AND ts<%s",
                      (self.ns + ":%", now - self.window))
            c.execute(
                "DELETE FROM gw_rate_keys WHERE key LIKE %s AND key NOT IN "
                "(SELECT DISTINCT key FROM gw_rate_hits)", (self.ns + ":%",))
            existing = {r["key"] for r in c.execute(
                "SELECT key FROM gw_rate_keys WHERE key = ANY(%s)",
                (keys,)).fetchall()}
            total = c.execute(
                "SELECT count(*) AS n FROM gw_rate_keys WHERE key LIKE %s",
                (self.ns + ":%",)).fetchone()["n"]
            new = [k for k in keys if k not in existing]
            if total + len(new) > self.max_keys:
                return False  # fail closed, never evict an active key
            for k in keys:
                if k in existing:
                    n = c.execute(
                        "SELECT count(*) AS n FROM gw_rate_hits "
                        "WHERE key=%s AND ts>=%s",
                        (k, now - self.window)).fetchone()["n"]
                    if n >= self.limit:
                        return False
            for k in keys:
                c.execute(
                    "INSERT INTO gw_rate_keys VALUES (%s,%s) "
                    "ON CONFLICT (key) DO UPDATE SET last_ts=EXCLUDED.last_ts",
                    (k, now))
                c.execute("INSERT INTO gw_rate_hits VALUES (%s,%s)", (k, now))
            return True


class PgSessionStore:
    """Shared MCP sessions + bounded event ring (100/session)."""

    def __init__(self, backend, ttl_seconds=86400, max_events=100):
        self.b, self.ttl, self.max_events = backend, ttl_seconds, max_events

    def create(self, sid, principal, protocol):
        now = time.time()
        with self.b._conn() as c:
            c.execute(
                "INSERT INTO gw_sessions VALUES (%s,%s,%s,0,%s,%s)",
                (sid, principal, protocol, now, now + self.ttl))

    def get(self, sid):
        with self.b._conn() as c:
            row = c.execute("SELECT * FROM gw_sessions WHERE sid=%s",
                            (sid,)).fetchone()
            if not row:
                return None
            if row["expires"] < time.time():
                c.execute("DELETE FROM gw_sessions WHERE sid=%s", (sid,))
                c.execute("DELETE FROM gw_session_events WHERE sid=%s", (sid,))
                return None
            events = c.execute(
                "SELECT seq, payload FROM gw_session_events WHERE sid=%s "
                "ORDER BY seq", (sid,)).fetchall()
        return {"principal": row["principal"], "protocol": row["protocol"],
                "seq": row["seq"],
                "events": [(e["seq"], e["payload"]) for e in events]}

    def set_protocol(self, sid, protocol):
        with self.b._conn() as c:
            c.execute("UPDATE gw_sessions SET protocol=%s WHERE sid=%s",
                      (protocol, sid))

    def emit(self, sid, payload):
        """Atomic seq allocation across replicas; trims ring to bound."""
        with self.b._conn() as c:
            row = c.execute(
                "UPDATE gw_sessions SET seq=seq+1 WHERE sid=%s "
                "RETURNING seq", (sid,)).fetchone()
            if not row:
                raise KeyError(sid)
            seq = row["seq"]
            c.execute("INSERT INTO gw_session_events VALUES (%s,%s,%s)",
                      (sid, seq, json.dumps(payload)))
            c.execute(
                "DELETE FROM gw_session_events WHERE sid=%s AND seq<=%s",
                (sid, seq - self.max_events))
            return seq

    def events_after(self, sid, after_seq):
        with self.b._conn() as c:
            if not c.execute("SELECT 1 FROM gw_sessions WHERE sid=%s",
                             (sid,)).fetchone():
                return None  # session terminated (any replica)
            rows = c.execute(
                "SELECT seq, payload FROM gw_session_events "
                "WHERE sid=%s AND seq>%s ORDER BY seq",
                (sid, after_seq)).fetchall()
        return [(r["seq"], r["payload"]) for r in rows]

    def delete(self, sid):
        with self.b._conn() as c:
            c.execute("DELETE FROM gw_sessions WHERE sid=%s", (sid,))
            c.execute("DELETE FROM gw_session_events WHERE sid=%s", (sid,))
