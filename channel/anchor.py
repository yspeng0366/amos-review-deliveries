"""CH-4 independent anchor: signed checkpoint pushed to the git remote.

The checkpoint (seq+hash+HMAC with a key the ledger writer need not hold for
verification of history) is committed to a dedicated path and pushed; the
remote's history is the independent permission domain. Verification reads
the anchored checkpoint back from a git ref (default origin/master), never
from the local ledger DB, and checks it is a prefix of the current chain.
Rewriting local history without the checkpoint key / remote write access is
detected. Push touches ONLY the anchor path.
"""
import json,os,subprocess,sys
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from protocol import ProtocolError

def _git(repo,*args):
    r=subprocess.run(["git","-C",repo,*args],capture_output=True,text=True)
    if r.returncode!=0: raise ProtocolError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()

def write_anchor(repo,rel_path,checkpoint):
    path=os.path.join(repo,rel_path); os.makedirs(os.path.dirname(path),exist_ok=True)
    tmp=path+".tmp"
    with open(tmp,"w") as f: json.dump(checkpoint,f,sort_keys=True)
    os.replace(tmp,path); return path

def push_anchor(repo,rel_path,checkpoint,branch="master"):
    """Write+commit+push only the anchor file. Returns pushed commit SHA."""
    write_anchor(repo,rel_path,checkpoint)
    _git(repo,"add","--",rel_path)
    if not _git(repo,"status","--porcelain","--",rel_path):
        return _git(repo,"rev-parse","HEAD")  # unchanged anchor, already pushed
    _git(repo,"commit","-m",f"channel anchor checkpoint seq={checkpoint['seq']}","--",rel_path)
    _git(repo,"push","origin",branch)
    return _git(repo,"rev-parse","HEAD")

def read_anchor(repo,rel_path,ref="origin/master"):
    return json.loads(_git(repo,"show",f"{ref}:{rel_path}"))

def verify_against_anchor(channel,repo,rel_path,ref="origin/master"):
    return channel.verify_chain(read_anchor(repo,rel_path,ref))
