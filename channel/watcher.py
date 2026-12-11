"""CH-3 executable watcher: inbox dir -> validate/auth -> dispatch -> result writeback.
Cursor (seen) persisted in SQLite; restart does not re-execute.
Honest limit: wakes Muse executor locally; ChatGPT side still triggered by
repo writes + pointer accelerator, not unattended platform wakeup.
"""
import json,os,sqlite3,sys,time
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from protocol import Channel,ProtocolError,sign
class Watcher:
    def __init__(self,inbox,outbox,db,keys,executor,checkpoint_path=None,checkpoint_key=None):
        self.inbox,self.outbox,self.executor=inbox,outbox,executor
        self.channel=Channel(db,keys=keys,checkpoint_key=checkpoint_key)
        self.keys=keys; self.checkpoint_path=checkpoint_path
        self.db=sqlite3.connect(db); self.db.execute("CREATE TABLE IF NOT EXISTS seen(name TEXT PRIMARY KEY)")
        os.makedirs(outbox,exist_ok=True)
    def poll_once(self):
        done=[]
        for name in sorted(os.listdir(self.inbox)):
            if not name.endswith(".json"): continue
            if self.db.execute("SELECT 1 FROM seen WHERE name=?",(name,)).fetchone(): continue
            with open(os.path.join(self.inbox,name)) as f: env=json.load(f)
            try: self.channel.submit(env)
            except ProtocolError as e:
                self._write(name,{"status":"rejected","error":str(e)}); self._mark(name); continue
            result=self.executor(env)
            out={"schema_version":"1.0","kind":"result","id":env["id"]+"-result",
                 "nonce":env["nonce"]+"-result-nonce","idempotency_key":env["idempotency_key"]+"-result",
                 "actor":"muse","created_at":env["created_at"],
                 "payload":{"summary":str(result)[:500]}}
            out["signature"]=sign(out,self.keys["muse"])
            self.channel.submit(out)
            self._write(name,out); self._mark(name); done.append(name)
        if self.checkpoint_path and self.channel.checkpoint_key:
            with open(self.checkpoint_path,"w") as f: json.dump(self.channel.checkpoint(),f)
        return done
    def _mark(self,name):
        self.db.execute("INSERT OR IGNORE INTO seen VALUES(?)",(name,)); self.db.commit()
    def _write(self,name,obj):
        with open(os.path.join(self.outbox,name),"w") as f: json.dump(obj,f,sort_keys=True)
    def run(self,interval=60,iterations=None):
        n=0
        while iterations is None or n<iterations:
            self.poll_once(); n+=1
            if iterations is None or n<iterations: time.sleep(interval)
if __name__=="__main__":
    print("watcher module; configure inbox/outbox/db/keys via embedding (non-production)")
