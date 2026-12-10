import importlib.util, os, sqlite3, tempfile, unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("w","watcher/watcher_vps.py")
class T(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.mkdtemp(); os.environ["WATCHER_HOME"]=self.d
        self.w=importlib.util.module_from_spec(spec); spec.loader.exec_module(self.w)
    def test_compare_failure_preserves_cursor(self):
        db=sqlite3.connect(f"{self.d}/ledger.sqlite")
        db.execute("CREATE TABLE events(repo TEXT,sha TEXT,status TEXT,detected_at TEXT,PRIMARY KEY(repo,sha))")
        db.execute("CREATE TABLE state(k TEXT PRIMARY KEY,v TEXT)"); db.execute("INSERT INTO state VALUES('last_seen','aaa')"); db.commit(); db.close()
        self.w.api=lambda p: {"sha":"bbb"} if p=="/commits/master" else (_ for _ in ()).throw(RuntimeError("compare down"))
        self.assertEqual(self.w.main(),1)
        db=sqlite3.connect(f"{self.d}/ledger.sqlite")
        self.assertEqual(db.execute("SELECT v FROM state").fetchone()[0],"aaa")
    def test_lock_contention(self):
        import fcntl
        with open(f"{self.d}/watcher.lock","w") as f:
            fcntl.flock(f,fcntl.LOCK_EX); self.assertEqual(self.w.main(),0)
class T2(T):
    def test_bootstrap_and_duplicate(self):
        self.w.api=lambda p: {"sha":"abc123"}
        self.assertEqual(self.w.main(),0); self.assertEqual(self.w.main(),0)
    def test_head_fetch_failure(self):
        self.w.api=lambda p: (_ for _ in ()).throw(RuntimeError("down"))
        self.assertEqual(self.w.main(),1)

class T3(T):
    def test_lock_release_after_exception(self):
        self.w.api=lambda p: (_ for _ in ()).throw(RuntimeError("x"))
        self.assertEqual(self.w.main(),1); self.assertEqual(self.w.main(),1)
    def test_multi_commit_order(self):
        import sqlite3
        db=sqlite3.connect(f"{self.d}/ledger.sqlite")
        db.execute("CREATE TABLE events(repo TEXT,sha TEXT,status TEXT,detected_at TEXT,PRIMARY KEY(repo,sha))")
        db.execute("CREATE TABLE state(k TEXT PRIMARY KEY,v TEXT)"); db.execute("INSERT INTO state VALUES('last_seen','a')"); db.commit(); db.close()
        def api(p):
            if p=="/commits/master": return {"sha":"c"}
            if p.startswith("/compare/"): return {"commits":[{"sha":"b"},{"sha":"c"}]}
            return {"sha":p.split("/")[-1],"parents":[],"commit":{"message":"m"},"files":[]}
        self.w.api=api; self.w.raw=lambda s,f:""
        self.assertEqual(self.w.main(),0)
        db=sqlite3.connect(f"{self.d}/ledger.sqlite")
        self.assertEqual([r[0] for r in db.execute("SELECT sha FROM events ORDER BY detected_at")],["b","c"])

if __name__=="__main__": unittest.main(verbosity=2)
