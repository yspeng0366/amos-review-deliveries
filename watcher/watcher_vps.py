#!/usr/bin/env python3
"""TEMP-AUTO-02 VPS watcher: GitHub public API, no git binary needed."""
import json, os, sqlite3, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path
REPO="yspeng0366/amos-review-deliveries"
HOME=Path(os.environ.get("WATCHER_HOME","/opt/delivery-watcher")); BUNDLES=HOME/"bundles"; DB=HOME/"ledger.sqlite"
def api(path):
    req=urllib.request.Request(f"https://api.github.com/repos/{REPO}{path}",
        headers={"Accept":"application/vnd.github+json","User-Agent":"temp-auto-watcher"})
    with urllib.request.urlopen(req, timeout=20) as r: return json.load(r)
def main():
    HOME.mkdir(parents=True,exist_ok=True); BUNDLES.mkdir(exist_ok=True)
    try: head=api("/commits/master")["sha"]
    except Exception as e: print(f"fetch failed, retry next minute: {type(e).__name__}"); return 1
    db=sqlite3.connect(DB)
    db.execute("CREATE TABLE IF NOT EXISTS events(repo TEXT,sha TEXT,status TEXT,detected_at TEXT,PRIMARY KEY(repo,sha))")
    db.execute("CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY,v TEXT)")
    row=db.execute("SELECT v FROM state WHERE k='last_seen'").fetchone()
    if row is None:
        db.execute("INSERT INTO state VALUES('last_seen',?)",(head,)); db.commit()
        print(f"bootstrap baseline {head[:7]}"); return 0
    last=row[0]
    if last==head: print(f"no new delivery ({head[:7]})"); return 0
    try: commits=api(f"/compare/{last}...{head}")["commits"]
    except Exception: commits=[api(f"/commits/{head}")]
    for c in commits:
        sha=c["sha"]
        db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?)",(REPO,sha,"detected",datetime.now(timezone.utc).isoformat())); db.commit()
        try:
            detail=api(f"/commits/{sha}"); files=[f["filename"] for f in detail.get("files",[])]
            tmp=BUNDLES/f".{sha}.tmp"
            tmp.write_text(f"# Delivery event\n- delivery_sha: {sha}\n- parents: {[p['sha'] for p in detail.get('parents',[])]}\n- message: {detail['commit']['message'].splitlines()[0]}\n- detected_at: {datetime.now(timezone.utc).isoformat()}\n- ref: refs/heads/master\n- status: DETECTED_NOT_REVIEWED\n- changed_files: {len(files)}\n\n"+"\n".join(f"- {f}" for f in files)+"\n")
            tmp.rename(BUNDLES/f"{sha}.md")
            db.execute("UPDATE events SET status='bundle_ready' WHERE repo=? AND sha=?",(REPO,sha))
            print(f"NEW delivery {sha} files={len(files)} status=DETECTED_NOT_REVIEWED")
        except Exception as e:
            db.execute("UPDATE events SET status='collection_failed' WHERE repo=? AND sha=?",(REPO,sha))
            print(f"collection_failed {sha}: {type(e).__name__}")
        db.commit()
    db.execute("UPDATE state SET v=? WHERE k='last_seen'",(head,)); db.commit(); return 0
if __name__=="__main__": sys.exit(main())
