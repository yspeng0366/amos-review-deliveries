#!/usr/bin/env python3
"""TEMP-AUTO-01 disposable delivery watcher. Polls master, dedupes by SHA, writes event bundles."""
import json, os, sqlite3, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
REPO = "yspeng0366/amos-review-deliveries"; REF = "refs/heads/master"
HOME = Path(os.environ.get("WATCHER_HOME", Path.home()/"workspace/delivery-watcher"))
CLONE = HOME/"clone"; DB = HOME/"ledger.sqlite"; BUNDLES = HOME/"bundles"
def run(*a, cwd=None): return subprocess.run(a, cwd=cwd, capture_output=True, text=True)
def main():
    HOME.mkdir(parents=True, exist_ok=True); BUNDLES.mkdir(exist_ok=True)
    if not CLONE.exists():
        r = run("git","clone","-q",f"https://github.com/{REPO}.git",str(CLONE))
        if r.returncode: print("clone failed", r.stderr[-200:]); return 1
    r = run("git","fetch","-q","origin","master",cwd=CLONE)
    if r.returncode: print("fetch failed (will retry next poll)"); return 0
    sha = run("git","rev-parse","origin/master",cwd=CLONE).stdout.strip()
    parent = run("git","rev-parse","origin/master^",cwd=CLONE).stdout.strip()
    db = sqlite3.connect(DB)
    db.execute("CREATE TABLE IF NOT EXISTS events(repo TEXT, sha TEXT, status TEXT, detected_at TEXT, PRIMARY KEY(repo,sha))")
    cur = db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?)",
                     (REPO, sha, "detected", datetime.now(timezone.utc).isoformat()))
    db.commit()
    if cur.rowcount == 0:
        print(f"no new delivery ({sha[:7]} already recorded)"); return 0
    files = run("git","diff","--name-only",f"{parent}..{sha}",cwd=CLONE).stdout.splitlines()
    bundle = BUNDLES/f"{sha}.md"
    bundle.write_text(f"# Delivery event\n- delivery_sha: {sha}\n- parent_sha: {parent}\n"
        f"- detected_at: {datetime.now(timezone.utc).isoformat()}\n- ref: {REF}\n"
        f"- status: DETECTED_NOT_REVIEWED\n- changed_files: {len(files)}\n\n" +
        "\n".join(f"- {f}" for f in files) +
        f"\n\nReport: https://raw.githubusercontent.com/{REPO}/{sha}/P0B_REVISION4_DELIVERY_REPORT.md\n")
    db.execute("UPDATE events SET status='bundle_ready' WHERE repo=? AND sha=?", (REPO, sha)); db.commit()
    print(f"NEW delivery {sha} files={len(files)} bundle={bundle} status=DETECTED_NOT_REVIEWED")
    return 0
if __name__ == "__main__": sys.exit(main())
