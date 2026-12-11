"""CH-3 executable watcher Rev3: crash-window exactly-once + multi-watcher.

State machine per inbox file, in the same SQLite DB (BEGIN IMMEDIATE):
  (none) --claim(owner,lease,fencing=1)--> claimed
  claimed --store_result(fencing)--> executed   (result envelope persisted)
  executed --finish(fencing)--> done            (after atomic outbox write)
Crash windows:
  * after claim, before result stored: lease expires, another watcher takes
    over with fencing+1 and re-invokes executor with the SAME deterministic
    idempotency_key; executor contract = dedupe by that key, so the side
    effect is exactly-once. Stale owner transitions are fencing-rejected.
  * after result stored: recovery never re-executes; it only re-submits the
    stored result envelope (ledger idempotent replay_ok), rewrites outbox
    atomically (tmp+os.replace) and finishes.
Multi-watcher: claim is a single BEGIN IMMEDIATE insert/update; exactly one
watcher wins a live lease. Rejected envelopes are terminal 'done' with a
rejected outbox record, claimed the same way.
Honest limit: executor must honour idempotency_key dedupe (documented
contract); ChatGPT side still triggered by repo writes + pointer.
"""
import hashlib,inspect,json,os,sqlite3,sys,time,uuid
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from protocol import Channel,ProtocolError,sign

class CrashInjected(Exception): pass

def adapt_executor(executor):
    """Resolve executor arity ONCE at registration (Rev5 CH4-R4-2).

    Current contract: executor(env, idempotency_key, fencing). A legacy
    2-arg executor is wrapped explicitly here, before any side effect;
    runtime TypeErrors from inside an executor are never reinterpreted
    as signature mismatch and never trigger a second call.
    """
    if not callable(executor): raise TypeError("executor is not callable")
    try: sig=inspect.signature(executor)
    except (TypeError,ValueError): return executor  # assume current contract
    try:
        sig.bind(object(),object(),1); return executor
    except TypeError:
        pass
    try:
        sig.bind(object(),object())
    except TypeError:
        raise TypeError("executor must accept (env, idempotency_key, fencing) "
                        "or legacy (env, idempotency_key)") from None
    def legacy(env,key,fencing):
        return executor(env,key)
    legacy.legacy_executor=True
    return legacy

class Watcher:
    def __init__(self,inbox,outbox,db,keys,executor,checkpoint_path=None,
                 checkpoint_key=None,owner=None,lease_seconds=30,crash_at=None):
        self.inbox,self.outbox=inbox,outbox
        self.executor=adapt_executor(executor)
        self.channel=Channel(db,keys=keys,checkpoint_key=checkpoint_key)
        self.keys=keys; self.checkpoint_path=checkpoint_path
        self.owner=owner or uuid.uuid4().hex
        self.lease_seconds=lease_seconds; self.crash_at=crash_at
        self.db=sqlite3.connect(db,timeout=30,isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA busy_timeout=30000")
        cols=[r[1] for r in self.db.execute("PRAGMA table_info(jobs)")]
        if cols and "content_hash" not in cols:
            self.db.execute("ALTER TABLE jobs RENAME TO jobs_rev3")
            cols=[]
        self.db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            name TEXT,content_hash TEXT,state TEXT,owner TEXT,fencing INTEGER,
            lease_until REAL,result TEXT,PRIMARY KEY(name,content_hash))""")
        os.makedirs(outbox,exist_ok=True)
    def _crash(self,point):
        if self.crash_at==point: raise CrashInjected(point)
    def _claim(self,name,chash):
        """Return fencing token if we own the job now, else None."""
        now=time.time(); self.db.execute("BEGIN IMMEDIATE")
        try:
            row=self.db.execute("SELECT state,owner,fencing,lease_until FROM jobs WHERE name=? AND content_hash=?",(name,chash)).fetchone()
            if row is None:
                self.db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,NULL)",
                                (name,chash,"claimed",self.owner,1,now+self.lease_seconds))
                self.db.execute("COMMIT"); return 1
            state,owner,fencing,lease=row
            if state=="done": self.db.execute("COMMIT"); return None
            if owner==self.owner and lease>now:
                self.db.execute("COMMIT"); return fencing
            if lease>now: self.db.execute("COMMIT"); return None  # live lease, other watcher
            fencing+=1  # takeover after expiry; stale owner now fenced out
            self.db.execute("UPDATE jobs SET owner=?,fencing=?,lease_until=? WHERE name=? AND content_hash=?",
                            (self.owner,fencing,now+self.lease_seconds,name,chash))
            self.db.execute("COMMIT"); return fencing
        except Exception:
            self.db.execute("ROLLBACK"); raise
    _LEGAL={"executed":{"claimed"},"done":{"executed"}}
    def _transition(self,name,fencing,state,result=None,chash=None):
        if chash is None:  # legacy callers/tests: resolve sole job for name
            rows=self.db.execute("SELECT content_hash FROM jobs WHERE name=?",(name,)).fetchall()
            if len(rows)!=1: raise ProtocolError("fencing: ambiguous job identity")
            chash=rows[0][0]
        self.db.execute("BEGIN IMMEDIATE")
        try:
            cur=self.db.execute(
                "UPDATE jobs SET state=?,result=COALESCE(?,result) WHERE name=? AND content_hash=? AND owner=? AND fencing=? AND lease_until>? AND state IN (%s)"
                % ",".join("?"*len(self._LEGAL[state])),
                (state,result,name,chash,self.owner,fencing,time.time(),*sorted(self._LEGAL[state])))
            if cur.rowcount!=1:
                self.db.execute("ROLLBACK"); raise ProtocolError("fencing: stale watcher or expired lease")
            self.db.execute("COMMIT")
        except ProtocolError: raise
        except Exception:
            self.db.execute("ROLLBACK"); raise
    def _job(self,name,chash):
        return self.db.execute("SELECT state,result FROM jobs WHERE name=? AND content_hash=?",(name,chash)).fetchone()
    def poll_once(self):
        done=[]
        for name in sorted(os.listdir(self.inbox)):
            if not name.endswith(".json"): continue
            raw=open(os.path.join(self.inbox,name),"rb").read()
            chash=hashlib.sha256(raw).hexdigest()
            fencing=self._claim(name,chash)
            if fencing is None: continue
            self._crash("after_claim")
            state,stored=self._job(name,chash)
            if state=="executed" and stored:
                out=json.loads(stored)  # recovery: never re-execute
            else:
                env=json.loads(raw)
                try: self.channel.submit(env)
                except ProtocolError as e:
                    out={"status":"rejected","error":str(e)}
                    self._transition(name,fencing,"executed",json.dumps(out,sort_keys=True),chash)
                    self._write(name,out); self._transition(name,fencing,"done",chash=chash)
                    continue
                # Single call, fencing always passed. Any exception
                # (incl. TypeError after a side effect) propagates;
                # recovery replays via lease takeover + same idem key.
                result=self.executor(env,env["idempotency_key"],fencing)
                self._crash("after_executor")
                out={"schema_version":"1.0","kind":"result","id":env["id"]+"-result",
                     "nonce":env["nonce"]+"-result-nonce","idempotency_key":env["idempotency_key"]+"-result",
                     "actor":"muse","created_at":env["created_at"],
                     "payload":{"summary":str(result)[:500]}}
                out["signature"]=sign(out,self.keys["muse"])
                # Persist result BEFORE outbox/ledger side effects complete.
                self._transition(name,fencing,"executed",json.dumps(out,sort_keys=True),chash)
            self._crash("after_result_stored")
            if out.get("kind")=="result": self.channel.submit(out)  # idempotent replay_ok
            self._write(name,out)
            self._crash("after_outbox")
            self._transition(name,fencing,"done",chash=chash); done.append(name)
        if self.checkpoint_path and self.channel.checkpoint_key:
            tmp=self.checkpoint_path+".tmp"
            with open(tmp,"w") as f: json.dump(self.channel.checkpoint(),f)
            os.replace(tmp,self.checkpoint_path)
        return done
    def _write(self,name,obj):
        tmp=os.path.join(self.outbox,name+".tmp")
        with open(tmp,"w") as f: json.dump(obj,f,sort_keys=True)
        os.replace(tmp,os.path.join(self.outbox,name))
    def run(self,interval=60,iterations=None):
        n=0
        while iterations is None or n<iterations:
            self.poll_once(); n+=1
            if iterations is None or n<iterations: time.sleep(interval)
if __name__=="__main__":
    print("watcher module; configure inbox/outbox/db/keys via embedding (non-production)")
