"""Formal channel protocol Rev2 (non-production).
CH-1 HMAC-SHA256 signature binds actor to per-actor key.
CH-2 BEGIN IMMEDIATE atomic ledger append.
CH-4 signed checkpoint anchor (separate checkpoint key).
"""
import datetime,hashlib,hmac,json,re,sqlite3,time
SHA_RE=re.compile(r"^[0-9a-f]{40}$")
VERDICTS={"PASS","REVISE","NEEDS REVISION","FAIL","BLOCKED"}
KINDS={"task","delivery","review","cancel","result"}
ACTORS={"chatgpt","muse","admin"}
# CH-1 permission matrix: authenticated actor may only submit these kinds.
# admin is break-glass for task/cancel only; it cannot forge review/result.
PERMISSIONS={
 "chatgpt":{"task","review","cancel"},
 "muse":{"delivery","result"},
 "admin":{"task","cancel"}}
PAYLOAD_FIELDS={
 "task":{"objective","base_sha"},"delivery":{"summary","base_sha"},
 "result":{"summary","base_sha"},"review":{"verdict","delivery_sha","blockers"},
 "cancel":{"target_id"}}
class ProtocolError(ValueError): pass
def _req(env,fields):
    for f in fields:
        if f not in env or env[f] in (None,""): raise ProtocolError(f"missing {f}")
def validate_envelope(env):
    if not isinstance(env,dict): raise ProtocolError("envelope must be object")
    _req(env,["schema_version","kind","id","nonce","idempotency_key","actor","created_at","payload","signature"])
    if env["schema_version"]!="1.0": raise ProtocolError("schema_version")
    if env["kind"] not in KINDS: raise ProtocolError("kind")
    if env["actor"] not in ACTORS: raise ProtocolError("actor")
    for f in ("id","nonce","idempotency_key","created_at","signature"):
        if not isinstance(env[f],str) or not env[f]: raise ProtocolError(f"{f} type")
    if len(env["nonce"])<16 or len(env["nonce"])>128 or not re.match(r"^[A-Za-z0-9_-]+$",env["nonce"]):
        raise ProtocolError("nonce format")
    if not re.match(r"^[0-9a-f]{64}$",env["signature"]): raise ProtocolError("signature format")
    if len(env["id"])>128 or len(env["idempotency_key"])>128: raise ProtocolError("id too long")
    for f in ("id","idempotency_key"):
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$",env[f]):
            raise ProtocolError(f"{f} charset")
    try: _ts=datetime.datetime.fromisoformat(env["created_at"].replace("Z","+00:00"))
    except Exception: raise ProtocolError("created_at not ISO8601")
    if _ts.tzinfo is None: raise ProtocolError("created_at must carry timezone")
    if not isinstance(env["payload"],dict): raise ProtocolError("payload")
    p=env["payload"]
    extra_p=set(p)-PAYLOAD_FIELDS[env["kind"]]
    if extra_p: raise ProtocolError(f"unknown payload fields {extra_p}")
    if env["kind"]=="review":
        _req(p,["verdict","delivery_sha"])
        if not isinstance(p["verdict"],str) or p["verdict"] not in VERDICTS: raise ProtocolError("verdict enum")
        if not isinstance(p["delivery_sha"],str) or not SHA_RE.match(p["delivery_sha"]): raise ProtocolError("delivery_sha format")
        if not isinstance(p.get("blockers",[]),list) or len(p.get("blockers",[]))>100: raise ProtocolError("blockers type/count")
        for b in p.get("blockers",[]):
            if not isinstance(b,str) or len(b)>64 or not re.match(r"^[A-Z][A-Z0-9_-]*$",b): raise ProtocolError("blocker id format")
    if env["kind"] in ("task","delivery","result"):
        _req(p,["objective"] if env["kind"]=="task" else ["summary"])
        _f="objective" if env["kind"]=="task" else "summary"
        if not isinstance(p[_f],str) or not (1<=len(p[_f])<=2000): raise ProtocolError(f"{_f} type/length")
        if "base_sha" in p and (not isinstance(p["base_sha"],str) or not SHA_RE.match(p["base_sha"])): raise ProtocolError("base_sha format")
    if env["kind"]=="cancel":
        _req(p,["target_id"])
        if not isinstance(p["target_id"],str) or len(p["target_id"])>128: raise ProtocolError("target_id type")
    extra=set(env)-{"schema_version","kind","id","nonce","idempotency_key","actor","created_at","payload","signature"}
    if extra: raise ProtocolError(f"unknown fields {extra}")
    return env
def canonical(env): return json.dumps(env,sort_keys=True,separators=(",",":")).encode()
def _unsigned(env): return {k:v for k,v in env.items() if k!="signature"}
def sign(env,key):
    return hmac.new(key.encode(),canonical(_unsigned(env)),hashlib.sha256).hexdigest()
def content_hash(env): return hashlib.sha256(canonical(env)).hexdigest()
class Channel:
    def __init__(self,db=":memory:",keys=None,checkpoint_key=None):
        self.keys=keys or {}; self.checkpoint_key=checkpoint_key
        self.db=sqlite3.connect(db,timeout=30,isolation_level=None)
        try:
            self.db.execute("PRAGMA busy_timeout=30000")
            self._set_wal()
            self._migrate()
        except BaseException:
            self.db.close(); raise
    def _set_wal(self):
        # Concurrent first start on a fresh DB: switching journal mode can
        # return SQLITE_BUSY without invoking the busy handler while a peer
        # holds the file, so retry briefly instead of failing startup.
        deadline=time.monotonic()+30
        while True:
            try:
                self.db.execute("PRAGMA journal_mode=WAL"); return
            except sqlite3.OperationalError as e:
                if "locked" not in str(e) or time.monotonic()>=deadline: raise
                time.sleep(0.05)
    def _migrate(self):
        # C-1: transactional, re-entrant schema migration. BEGIN IMMEDIATE
        # takes the write lock up front (waiting up to busy_timeout), so
        # concurrent first upgrades serialize; the schema is re-read inside
        # the transaction, hence a peer that already added env_id makes this
        # a no-op instead of a duplicate-column error. Backfill of NULL
        # env_id also heals a crash-partial legacy migration (column added,
        # backfill never finished). All-or-nothing: any failure rolls back.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("CREATE TABLE IF NOT EXISTS ledger(seq INTEGER PRIMARY KEY,hash TEXT,prev TEXT,nonce TEXT UNIQUE,idem TEXT UNIQUE,body TEXT)")
            cols=[r[1] for r in self.db.execute("PRAGMA table_info(ledger)")]
            if "env_id" not in cols:
                self.db.execute("ALTER TABLE ledger ADD COLUMN env_id TEXT")
            for seq,body in self.db.execute(
                    "SELECT seq,body FROM ledger WHERE env_id IS NULL").fetchall():
                self.db.execute("UPDATE ledger SET env_id=? WHERE seq=?",
                                (json.loads(body).get("id"),seq))
            self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ledger_env_id ON ledger(env_id)")
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK"); raise
    def _authenticate(self,env):
        key=self.keys.get(env["actor"])
        if not key: raise ProtocolError("unauthenticated actor: no key")
        if not hmac.compare_digest(sign(env,key),env["signature"]):
            raise ProtocolError("bad signature")
    def submit(self,env):
        validate_envelope(env); self._authenticate(env)
        if env["kind"] not in PERMISSIONS[env["actor"]]:
            raise ProtocolError(f"forbidden: {env['actor']} may not submit {env['kind']}")
        h=content_hash(env)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row=self.db.execute("SELECT hash,body FROM ledger WHERE idem=?",(env["idempotency_key"],)).fetchone()
            if row:
                self.db.execute("COMMIT")
                if content_hash(json.loads(row[1]))==h: return {"status":"replay_ok","hash":row[0]}
                raise ProtocolError("idempotency_key reuse with different content")
            dup=self.db.execute("SELECT body FROM ledger WHERE env_id=?",(env["id"],)).fetchone()
            if dup:
                self.db.execute("ROLLBACK")
                raise ProtocolError("envelope id reuse with different content (immutable task identity)")
            if self.db.execute("SELECT 1 FROM ledger WHERE nonce=?",(env["nonce"],)).fetchone():
                self.db.execute("ROLLBACK"); raise ProtocolError("nonce replay")
            prev=self.db.execute("SELECT hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
            prev=prev[0] if prev else "0"*64
            chain=hashlib.sha256((prev+h).encode()).hexdigest()
            self.db.execute("INSERT INTO ledger(hash,prev,nonce,idem,body,env_id) VALUES(?,?,?,?,?,?)",
                (chain,prev,env["nonce"],env["idempotency_key"],canonical(env).decode(),env["id"]))
            self.db.execute("COMMIT")
        except ProtocolError: raise
        except sqlite3.IntegrityError as e:
            self.db.execute("ROLLBACK"); raise ProtocolError(f"replay: {e}")
        return {"status":"accepted","hash":chain,"prev":prev}
    def head(self):
        r=self.db.execute("SELECT seq,hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
        return {"seq":r[0],"hash":r[1]} if r else {"seq":0,"hash":"0"*64}
    def checkpoint(self):
        """CH-4: signed anchor of ledger head, for storage in independent domain."""
        if not self.checkpoint_key: raise ProtocolError("no checkpoint key")
        cp=self.head()
        cp["signature"]=hmac.new(self.checkpoint_key.encode(),canonical(cp),hashlib.sha256).hexdigest()
        return cp
    def verify_chain(self,checkpoint=None):
        prev="0"*64; seq=0; at_anchor=None
        for s,chain,p,body in self.db.execute("SELECT seq,hash,prev,body FROM ledger ORDER BY seq"):
            if p!=prev: return False
            if hashlib.sha256((prev+content_hash(json.loads(body))).encode()).hexdigest()!=chain: return False
            prev=chain; seq=s
            if checkpoint is not None and s==checkpoint.get("seq"): at_anchor=chain
        if checkpoint is not None:
            if not self.checkpoint_key: return False
            sig=checkpoint.get("signature","")
            expect=hmac.new(self.checkpoint_key.encode(),canonical({"seq":checkpoint["seq"],"hash":checkpoint["hash"]}),hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig,expect): return False
            # Prefix anchor: ledger may grow past checkpoint, but the anchored
            # prefix must be present and identical (rewrite/truncation fails).
            if checkpoint["seq"]==0:
                if checkpoint["hash"]!="0"*64: return False
            elif at_anchor!=checkpoint["hash"]: return False
        return True
def scan_inbox(files,seen):
    out=[]
    for name,env in files.items():
        if name in seen: continue
        validate_envelope(env); out.append(name)
    return sorted(out)
