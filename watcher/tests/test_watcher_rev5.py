"""Rev5 regression: P0B glob, force-push recovery, bundle_ready dedupe."""
import fnmatch, importlib.util, os, sqlite3, subprocess, tempfile, unittest
from pathlib import Path

def load(home):
    os.environ["WATCHER_HOME"] = home
    spec = importlib.util.spec_from_file_location("w5", "watcher/watcher.py")
    w = importlib.util.module_from_spec(spec); spec.loader.exec_module(w)
    return w

def sh(*a, cwd):
    subprocess.run(a, cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.home = f"{self.d}/home"
        os.makedirs(self.home)
        sh("git", "init", "-q", "-b", "master", f"{self.d}/origin", cwd=self.d)
        self.origin = f"{self.d}/origin"
        Path(self.origin, "P0B_PG12_PG17_REPORT.md").write_text("x")
        sh("git", "add", ".", cwd=self.origin); sh("git", "commit", "-qm", "c1", cwd=self.origin)
        sh("git", "clone", "-q", self.origin, f"{self.home}/clone", cwd=self.d)
        self.w = load(self.home)
    def head(self):
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.origin,
                              capture_output=True, text=True).stdout.strip()
    def commit(self, name):
        Path(self.origin, name).write_text(name)
        sh("git", "add", ".", cwd=self.origin); sh("git", "commit", "-qm", name, cwd=self.origin)
        return self.head()
    def events(self):
        db = sqlite3.connect(f"{self.home}/ledger.sqlite")
        rows = db.execute("SELECT sha,status FROM events ORDER BY detected_at").fetchall()
        last = db.execute("SELECT v FROM state WHERE k='last_seen'").fetchone()[0]
        db.close(); return rows, last

    def test_p0b_glob(self):
        self.assertTrue(any(fnmatch.fnmatch("P0B_PG12_PG17_REPORT.md", g)
                            for g in self.w.REPORT_GLOBS))

    def test_bundle_ready_dedupe_after_crash(self):
        self.assertEqual(self.w.main(), 0)          # bootstrap
        sha = self.commit("a.md")
        self.assertEqual(self.w.main(), 0)          # bundle_ready, cursor advances
        # simulate crash before cursor advance: rewind cursor, rerun
        db = sqlite3.connect(f"{self.home}/ledger.sqlite")
        db.execute("UPDATE state SET v=(SELECT sha FROM events LIMIT 1)"); db.commit()
        # actually rewind to parent so seq contains sha again
        parent = subprocess.run(["git", "rev-parse", "HEAD~1"], cwd=self.origin,
                                capture_output=True, text=True).stdout.strip()
        db.execute("UPDATE state SET v=?", (parent,)); db.commit(); db.close()
        self.assertEqual(self.w.main(), 0)
        rows, last = self.events()
        self.assertEqual([r[0] for r in rows], [sha])   # not recollected
        self.assertEqual(last, sha)                      # cursor reconciled

    def test_force_push_recovery(self):
        self.assertEqual(self.w.main(), 0)
        old = self.commit("b.md"); self.assertEqual(self.w.main(), 0)
        # rewrite history: orphan commit force-pushed
        sh("git", "checkout", "-q", "--orphan", "newroot", cwd=self.origin)
        sh("git", "commit", "-qm", "rewritten", cwd=self.origin)
        sh("git", "branch", "-f", "master", "newroot", cwd=self.origin)
        sh("git", "checkout", "-q", "master", cwd=self.origin)
        new = self.head()
        self.assertEqual(self.w.main(), 0)          # must not raise
        rows, last = self.events()
        self.assertIn(new, [r[0] for r in rows])
        self.assertEqual(last, new)

if __name__ == "__main__":
    unittest.main(verbosity=2)
