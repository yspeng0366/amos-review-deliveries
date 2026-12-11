"""Durable executor (Rev5): persistent idempotency + fencing, real process.

Side effect and idempotency record commit in ONE SQLite transaction
(BEGIN IMMEDIATE): crash before commit -> neither happened, retry is safe;
crash after commit before response -> retry returns stored result, effect
not repeated. Fencing: executor records max fencing seen per key and
rejects stale (lower) fencing. Concurrent same-key calls serialize on
BEGIN IMMEDIATE; exactly one performs the effect.
Run as independent process: python3 executor.py <db> <key> <fencing> [crash]
crash=before_commit|after_commit simulates process death at that window.
"""
import json,os,sqlite3,sys

class StaleFencing(Exception): pass
class IdempotencyConflict(Exception): pass

class DurableExecutor:
    def __init__(self,db):
        self.db_path=db
        self.db=sqlite3.connect(db,timeout=30,isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL"); self.db.execute("PRAGMA busy_timeout=30000")
        self.db.execute("""CREATE TABLE IF NOT EXISTS executions(
            idem TEXT PRIMARY KEY,fencing INTEGER,result TEXT)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS effects(
            idem TEXT PRIMARY KEY,detail TEXT)""")
    def execute(self,key,fencing=1,detail="done",crash_at=None):
        if isinstance(fencing,bool) or not isinstance(fencing,int) or fencing<1:
            raise ValueError("fencing must be a positive integer")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row=self.db.execute("SELECT fencing,result FROM executions WHERE idem=?",(key,)).fetchone()
            if row and row[1]!=detail:
                self.db.execute("ROLLBACK")
                raise IdempotencyConflict(
                    "idempotency_key reuse with different effect detail")
            if row:
                if fencing<row[0]:
                    self.db.execute("ROLLBACK"); raise StaleFencing(f"fencing {fencing}<{row[0]}")
                if fencing>row[0]:
                    # Rev5 CH4-R4-1: replay by a newer owner must durably
                    # advance max fencing in this same transaction, so the
                    # old owner is stale afterwards even though no new
                    # effect/result is produced by this call.
                    cur=self.db.execute(
                        "UPDATE executions SET fencing=? WHERE idem=? AND fencing<?",
                        (fencing,key,fencing))
                    if cur.rowcount!=1:
                        self.db.execute("ROLLBACK")
                        raise StaleFencing(f"fencing {fencing} not advanced")
                self.db.execute("COMMIT"); return row[1]
            # effect + idempotency record: same transaction
            self.db.execute("INSERT INTO effects VALUES(?,?)",(key,detail))
            self.db.execute("INSERT INTO executions VALUES(?,?,?)",(key,fencing,detail))
            if crash_at=="before_commit":
                os._exit(70)  # process death: txn uncommitted -> rolled back
            self.db.execute("COMMIT")
        except (StaleFencing,IdempotencyConflict): raise
        except Exception:
            try: self.db.execute("ROLLBACK")
            except Exception: pass
            raise
        if crash_at=="after_commit":
            os._exit(71)  # committed, response lost
        return detail
    def effect_count(self,key=None):
        if key: return self.db.execute("SELECT COUNT(*) FROM effects WHERE idem=?",(key,)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM effects").fetchone()[0]

def subprocess_executor(db):
    """Executor callable spawning a fresh process per call (real restart)."""
    import subprocess
    def run(env,key,fencing=1):
        r=subprocess.run([sys.executable,os.path.abspath(__file__),db,key,str(fencing)],
                         capture_output=True,text=True,timeout=60)
        if r.returncode==3: raise StaleFencing(r.stderr.strip())
        if r.returncode!=0: raise RuntimeError(f"executor exit {r.returncode}: {r.stderr.strip()}")
        return json.loads(r.stdout)["result"]
    return run

if __name__=="__main__":
    db,key,fencing=sys.argv[1],sys.argv[2],int(sys.argv[3])
    crash=sys.argv[4] if len(sys.argv)>4 else None
    try:
        res=DurableExecutor(db).execute(key,fencing,crash_at=crash)
    except StaleFencing as e:
        print(str(e),file=sys.stderr); sys.exit(3)
    print(json.dumps({"result":res}))
