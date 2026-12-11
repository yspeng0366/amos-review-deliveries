"""CH-4 anchor Rev4: dedicated ref, fetch-fresh reads, monotonic, fail-closed.

Push uses git plumbing (hash-object/mktree/commit-tree) building a commit
whose tree contains ONLY the anchor file, pushed to refs/heads/channel-anchor
-- never the working branch, so unrelated local commits cannot ride along.
Parent is the current remote anchor commit; seq must strictly increase
(equal seq+same hash = idempotent no-op; lower seq = rollback, refused).
Non-fast-forward races retry: fetch, re-check monotonic, rebuild.
Read fetches the anchor ref first (freshness) and fails closed on any
unreachable/missing/malformed anchor. HMAC key boundary: checkpoint key
held only by anchor writer + verifier service; ledger writer need not hold
it. Independent permission domain = remote ref protection on
channel-anchor (hosting-side config, documented, not claimed here).
"""
import json,os,re,subprocess,sys
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from protocol import ProtocolError
ANCHOR_REF="refs/heads/channel-anchor"

def _git(repo,*args,check=True,input=None):
    r=subprocess.run(["git","-C",repo,*args],capture_output=True,text=True,input=input)
    if check and r.returncode!=0:
        raise ProtocolError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r

def _fetch_anchor(repo):
    r=_git(repo,"fetch","origin",f"+{ANCHOR_REF}:refs/remotes/origin/channel-anchor",check=False)
    if r.returncode!=0:
        # ref may not exist yet; distinguish via ls-remote
        ls=_git(repo,"ls-remote","origin",ANCHOR_REF,check=False)
        if ls.returncode!=0: raise ProtocolError(f"anchor remote unreachable: {ls.stderr.strip()}")
        if not ls.stdout.strip(): return None
        raise ProtocolError(f"anchor fetch failed: {r.stderr.strip()}")
    return _git(repo,"rev-parse","refs/remotes/origin/channel-anchor").stdout.strip()

def read_anchor(repo,rel_path,ref=None):
    """Fetch latest anchor ref then read; fail closed."""
    head=_fetch_anchor(repo)
    if head is None: raise ProtocolError("anchor missing on remote (fail closed)")
    r=_git(repo,"show",f"{head}:{rel_path}",check=False)
    if r.returncode!=0: raise ProtocolError("anchor file missing at remote ref (fail closed)")
    try: cp=json.loads(r.stdout)
    except Exception: raise ProtocolError("anchor malformed (fail closed)")
    _validate_checkpoint(cp)
    return cp

def _validate_checkpoint(cp):
    if not isinstance(cp,dict): raise ProtocolError("anchor malformed (fail closed)")
    seq=cp.get("seq")
    if isinstance(seq,bool) or not isinstance(seq,int) or seq<0:
        raise ProtocolError("anchor malformed seq (fail closed)")
    for f in ("hash","signature"):
        if not isinstance(cp.get(f),str) or not re.match(r"^[0-9a-f]{64}$",cp[f]):
            raise ProtocolError(f"anchor malformed {f} (fail closed)")

def push_anchor(repo,rel_path,checkpoint,branch=None,retries=5):
    _validate_checkpoint(checkpoint)
    body=json.dumps(checkpoint,sort_keys=True)
    for _ in range(retries):
        head=_fetch_anchor(repo)
        if head:
            cur=read_anchor(repo,rel_path)
            if checkpoint["seq"]<cur["seq"]:
                raise ProtocolError(f"anchor rollback refused: seq {checkpoint['seq']}<{cur['seq']}")
            if checkpoint["seq"]==cur["seq"]:
                if checkpoint.get("hash")==cur.get("hash"): return head
                raise ProtocolError("anchor same-seq different hash refused")
        blob=_git(repo,"hash-object","-w","--stdin",input=body).stdout.strip()
        # tree with only anchor path (nested dirs via mktree --missing? build flat entries)
        parts=rel_path.split("/")
        entry=f"100644 blob {blob}\t{parts[-1]}"
        tree=_git(repo,"mktree",input=entry+"\n").stdout.strip()
        for d in reversed(parts[:-1]):
            entry=f"040000 tree {tree}\t{d}"
            tree=_git(repo,"mktree",input=entry+"\n").stdout.strip()
        args=["commit-tree",tree,"-m",f"channel anchor checkpoint seq={checkpoint['seq']}"]
        if head: args[1:1]=["-p",head]
        commit=_git(repo,*args).stdout.strip()
        r=_git(repo,"push","origin",f"{commit}:{ANCHOR_REF}",check=False)
        if r.returncode==0: return commit
        # non-fast-forward race: loop refetches and rechecks monotonicity
    raise ProtocolError("anchor push race: retries exhausted")

def verify_against_anchor(channel,repo,rel_path,ref=None):
    return channel.verify_chain(read_anchor(repo,rel_path))
