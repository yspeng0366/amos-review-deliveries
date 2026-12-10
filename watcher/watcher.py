#!/usr/bin/env python3
"""TEMP-AUTO-01 rev1: multi-commit, resumable state machine, complete bundles."""
import os, sqlite3, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
REPO = "yspeng0366/amos-review-deliveries"; REF = "refs/heads/master"
HOME = Path(os.environ.get("WATCHER_HOME", Path.home()/"workspace/delivery-watcher"))
CLONE = HOME/"clone"; DB = HOME/"ledger.sqlite"; BUNDLES = HOME/"bundles"
REPORT_GLOBS = ["*DELIVERY_REPORT.md", "*TEST_REPORT*.md", "*EVIDENCE_INDEX*.md", "*SHA256SUMS*.txt", "P0B_*_REPORT.md"]
def run(*a, cwd=None):
    r = subprocess.run(a, cwd=cwd, capture_output=True, text=True)
    return r
def git(*a):
    r = run("git", *a, cwd=CLONE)
    if r.returncode: raise RuntimeError(f"git {' '.join(a)} failed: {r.stderr[-200:]}")
    return r.stdout.strip()
def bundle_for(sha):
    meta = git("show", "-s", "--format=%H%n%P%n%an%n%s", sha).splitlines()
    parents = meta[1].split() if len(meta) > 1 else []
    base = parents[0] if parents else "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    files = git("diff", "--name-only", f"{base}..{sha}").splitlines() if git("diff","--name-only",f"{base}..{sha}") else []
    tree = git("ls-tree", "-r", "--name-only", sha).splitlines()
    import fnmatch
    reports = [f for f in tree if any(fnmatch.fnmatch(Path(f).name, g) for g in REPORT_GLOBS)]
    lines = [f"# Delivery event", f"- delivery_sha: {sha}", f"- parents: {parents}",
             f"- author: {meta[2] if len(meta)>2 else ''}", f"- message: {meta[3] if len(meta)>3 else ''}",
             f"- detected_at: {datetime.now(timezone.utc).isoformat()}", f"- ref: {REF}",
             "- status: DETECTED_NOT_REVIEWED", f"- changed_files: {len(files)}", "",
             "## Changed files", *[f"- {f}" for f in files], "", "## Key reports (fixed SHA)"]
    lines += [f"- https://raw.githubusercontent.com/{REPO}/{sha}/{f}" for f in reports] or ["- missing: no report files at this SHA"]
    tmp = BUNDLES/f".{sha}.tmp"; tmp.write_text("\n".join(lines)+"\n")
    tmp.rename(BUNDLES/f"{sha}.md")
def main():
    HOME.mkdir(parents=True, exist_ok=True); BUNDLES.mkdir(exist_ok=True)
    if not CLONE.exists():
        r = run("git","clone","-q",f"https://github.com/{REPO}.git",str(CLONE))
        if r.returncode: print("clone failed"); return 1
    r = run("git","fetch","-q","origin","master",cwd=CLONE)
    if r.returncode: print("fetch failed, retry next poll"); return 1
    head = git("rev-parse", "origin/master")
    db = sqlite3.connect(DB)
    db.execute("CREATE TABLE IF NOT EXISTS events(repo TEXT, sha TEXT, status TEXT, detected_at TEXT, PRIMARY KEY(repo,sha))")
    db.execute("CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, v TEXT)")
    row = db.execute("SELECT v FROM state WHERE k='last_seen'").fetchone()
    if row is None:  # bootstrap: current HEAD as baseline, not a delivery
        db.execute("INSERT INTO state VALUES('last_seen',?)", (head,)); db.commit()
        print(f"bootstrap baseline {head[:7]}"); return 0
    last = row[0]
    # resume unfinished first
    pending = [r[0] for r in db.execute("SELECT sha FROM events WHERE status IN ('detected','collection_failed') ORDER BY detected_at")]
    recorded = {r[0] for r in db.execute("SELECT sha FROM events")}
    if last == head:
        seq = []
    elif run("git", "merge-base", "--is-ancestor", last, head, cwd=CLONE).returncode == 0:
        seq = git("rev-list", "--reverse", f"{last}..{head}").splitlines()
    else:  # force-push / rewritten history: last_seen not ancestor; reconcile to head only
        print(f"history_rewrite detected last_seen={last[:7]} head={head[:7]}; reconciling to head")
        seq = [head]
    todo = pending + [s for s in seq if s not in recorded]
    if not todo:
        if last != head:
            db.execute("UPDATE state SET v=? WHERE k='last_seen'", (head,)); db.commit()
        print(f"no new delivery ({head[:7]})"); return 0
    for sha in todo:
        db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?)",
                   (REPO, sha, "detected", datetime.now(timezone.utc).isoformat())); db.commit()
        try:
            bundle_for(sha)
            db.execute("UPDATE events SET status='bundle_ready' WHERE repo=? AND sha=?", (REPO, sha))
            print(f"NEW delivery {sha} bundle={BUNDLES}/{sha}.md status=DETECTED_NOT_REVIEWED")
        except Exception as e:
            db.execute("UPDATE events SET status='collection_failed' WHERE repo=? AND sha=?", (REPO, sha))
            print(f"collection_failed {sha}: {e}")
        db.commit()
    db.execute("UPDATE state SET v=? WHERE k='last_seen'", (head,)); db.commit()
    return 0
if __name__ == "__main__": sys.exit(main())
