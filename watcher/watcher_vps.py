#!/usr/bin/env python3
"""TEMP-AUTO-02 rev1 VPS watcher: lock, retry, no cursor loss, report contents."""
import fcntl, fnmatch, json, os, sqlite3, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path
REPO="yspeng0366/amos-review-deliveries"
HOME=Path(os.environ.get("WATCHER_HOME","/opt/delivery-watcher")); BUNDLES=HOME/"bundles"; DB=HOME/"ledger.sqlite"
def api(path):
    req=urllib.request.Request(f"https://api.github.com/repos/{REPO}{path}",
        headers={"Accept":"application/vnd.github+json","User-Agent":"temp-auto-watcher"})
    with urllib.request.urlopen(req, timeout=20) as r: return json.load(r)
def raw(sha, path):
    req=urllib.request.Request(f"https://raw.githubusercontent.com/{REPO}/{sha}/{path}",
        headers={"User-Agent":"temp-auto-watcher"})
    with urllib.request.urlopen(req, timeout=20) as r: return r.read().decode(errors="replace")
def collect(db, sha):
    detail=api(f"/commits/{sha}"); files=[f["filename"] for f in detail.get("files",[])]
    reports=[f for f in files if Path(f).suffix in (".md",".txt",".py",".yml",".yaml",".json")]
    blob={f["filename"]:f.get("sha") for f in detail.get("files",[])}
    out=[f"# Delivery event",f"- delivery_sha: {sha}",
         f"- parents: {[p['sha'] for p in detail.get('parents',[])]}",
         f"- message: {detail['commit']['message'].splitlines()[0]}",
         f"- detected_at: {datetime.now(timezone.utc).isoformat()}",
         "- ref: refs/heads/master","- status: DETECTED_NOT_REVIEWED",
         f"- changed_files: {len(files)}","","## Changed files",*[f"- {f}" for f in files],
         "","## Key reports (fixed SHA contents)"]
    import hashlib
    for f in reports:
        body=raw(sha,f)
        out += [f"### {f}", f"- blob_sha: {blob.get(f)} bytes: {len(body.encode())} sha256: {hashlib.sha256(body.encode()).hexdigest()}", body]
    out += ["","## Manifest"]
    for f in files:
        mode="embedded_text" if f in reports else "external_blob_ref"
        out.append(f"- {f} blob={blob.get(f)} mode={mode}")
    if not reports: out.append("- missing: no report files at this SHA")
    tmp=BUNDLES/f".{sha}.tmp"; tmp.write_text("\n".join(out)+"\n"); tmp.rename(BUNDLES/f"{sha}.md")
    db.execute("UPDATE events SET status='bundle_ready' WHERE repo=? AND sha=?",(REPO,sha))
    print(f"NEW delivery {sha} files={len(files)} status=DETECTED_NOT_REVIEWED")
def main():
    HOME.mkdir(parents=True,exist_ok=True); BUNDLES.mkdir(exist_ok=True)
    lock=open(HOME/"watcher.lock","w")
    try:
        try: fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: print("another run in progress, skipping"); return 0
        return _main_locked()
    finally: lock.close()
def _main_locked():
    db=sqlite3.connect(DB)
    db.execute("CREATE TABLE IF NOT EXISTS events(repo TEXT,sha TEXT,status TEXT,detected_at TEXT,PRIMARY KEY(repo,sha))")
    db.execute("CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY,v TEXT)")
    # retry failed/pending first, every run
    for (sha,) in db.execute("SELECT sha FROM events WHERE status IN ('detected','collection_failed') ORDER BY detected_at").fetchall():
        try: collect(db,sha)
        except Exception as e:
            db.execute("UPDATE events SET status='collection_failed' WHERE repo=? AND sha=?",(REPO,sha))
            print(f"collection_failed {sha}: {type(e).__name__}")
        db.commit()
    try: head=api("/commits/master")["sha"]
    except Exception as e: print(f"fetch failed, retry next minute: {type(e).__name__}"); return 1
    row=db.execute("SELECT v FROM state WHERE k='last_seen'").fetchone()
    if row is None:
        db.execute("INSERT INTO state VALUES('last_seen',?)",(head,)); db.commit()
        print(f"bootstrap baseline {head[:7]}"); return 0
    last=row[0]
    if last==head: print(f"no new delivery ({head[:7]})"); return 0
    try: commits=api(f"/compare/{last}...{head}")["commits"]
    except Exception as e:
        print(f"compare failed, cursor preserved: {type(e).__name__}"); return 1
    for c in commits:
        sha=c["sha"]
        db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?)",(REPO,sha,"detected",datetime.now(timezone.utc).isoformat())); db.commit()
        try: collect(db,sha)
        except Exception as e:
            db.execute("UPDATE events SET status='collection_failed' WHERE repo=? AND sha=?",(REPO,sha))
            print(f"collection_failed {sha}: {type(e).__name__}")
        db.commit()
    db.execute("UPDATE state SET v=? WHERE k='last_seen'",(head,)); db.commit(); return 0
if __name__=="__main__": sys.exit(main())
