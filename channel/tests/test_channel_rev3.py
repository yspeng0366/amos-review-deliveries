import sys,os,json,subprocess,threading,time,pytest
sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..'))
from protocol import Channel,sign,ProtocolError,PERMISSIONS
from watcher import Watcher,CrashInjected
from anchor import push_anchor,read_anchor,verify_against_anchor
KEYS={'chatgpt':'k-gpt','muse':'k-muse','admin':'k-admin'}
def env(i=1,actor='chatgpt',kind='task'):
    payload={'task':{'objective':'x'},'cancel':{'target_id':'t1'},
             'delivery':{'summary':'s'},'result':{'summary':'s'},
             'review':{'verdict':'PASS','delivery_sha':'a'*40}}[kind]
    e=dict(schema_version='1.0',kind=kind,id=f'{kind}{i}',nonce=f'nonce-{kind}-{i:012d}',
           idempotency_key=f'key-{kind}-{i}',actor=actor,
           created_at='2026-12-11T12:00:00+08:00',payload=payload)
    e['signature']=sign(e,KEYS[actor]); return e

def test_permission_matrix():
    for actor,kinds in PERMISSIONS.items():
        for kind in ('task','delivery','review','cancel','result'):
            c=Channel(keys=KEYS)
            if kind in kinds: assert c.submit(env(actor=actor,kind=kind))['status']=='accepted'
            else:
                with pytest.raises(ProtocolError,match='forbidden'):
                    c.submit(env(actor=actor,kind=kind))

class DedupExecutor:
    """Executor honouring idempotency_key contract; counts real effects."""
    def __init__(self): self.effects=[]; self.seen={}
    def __call__(self,env,key):
        if key in self.seen: return self.seen[key]
        self.effects.append(key); self.seen[key]='done'; return 'done'

def _setup(tmp_path):
    inbox=tmp_path/'in'; outbox=tmp_path/'out'; inbox.mkdir()
    (inbox/'a.json').write_text(json.dumps(env()))
    return inbox,outbox,str(tmp_path/'w.db')

@pytest.mark.parametrize('point',['after_claim','after_executor','after_result_stored','after_outbox'])
def test_crash_window_exactly_once(tmp_path,point):
    inbox,outbox,db=_setup(tmp_path); ex=DedupExecutor()
    w=Watcher(str(inbox),str(outbox),db,KEYS,ex,owner='w1',lease_seconds=0.05,crash_at=point)
    with pytest.raises(CrashInjected): w.poll_once()
    time.sleep(0.08)  # lease expiry -> takeover
    w2=Watcher(str(inbox),str(outbox),db,KEYS,ex,owner='w2',lease_seconds=5)
    assert w2.poll_once()==['a.json']
    assert ex.effects==['key-task-1']  # exactly one side effect
    assert json.loads((outbox/'a.json').read_text())['kind']=='result'
    assert w2.poll_once()==[] and ex.effects==['key-task-1']

def test_multi_watcher_single_winner(tmp_path):
    inbox,outbox,db=_setup(tmp_path); ex=DedupExecutor(); results=[]
    def run(owner):
        w=Watcher(str(inbox),str(outbox),db,KEYS,ex,owner=owner,lease_seconds=5)
        results.append(w.poll_once())
    ts=[threading.Thread(target=run,args=(f'w{i}',)) for i in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sum(len(r) for r in results)==1 and ex.effects==['key-task-1']

def test_stale_fencing_rejected(tmp_path):
    inbox,outbox,db=_setup(tmp_path); ex=DedupExecutor()
    w1=Watcher(str(inbox),str(outbox),db,KEYS,ex,owner='w1',lease_seconds=0.05,crash_at='after_claim')
    with pytest.raises(CrashInjected): w1.poll_once()
    time.sleep(0.08)
    w2=Watcher(str(inbox),str(outbox),db,KEYS,ex,owner='w2',lease_seconds=5)
    assert w2.poll_once()==['a.json']
    with pytest.raises(ProtocolError,match='fencing'):
        w1._transition('a.json',1,'done')

def _git(cwd,*a):
    subprocess.run(['git','-C',str(cwd),*a],check=True,capture_output=True,text=True)

def test_anchor_pushed_to_remote_detects_rewrite(tmp_path):
    bare=tmp_path/'remote.git'; repo=tmp_path/'repo'; repo.mkdir()
    subprocess.run(['git','init','--bare',str(bare)],check=True,capture_output=True)
    _git(repo,'init','-b','master'); _git(repo,'config','user.email','t@t'); _git(repo,'config','user.name','t')
    _git(repo,'remote','add','origin',str(bare))
    (repo/'README').write_text('x'); _git(repo,'add','.'); _git(repo,'commit','-m','init')
    _git(repo,'push','origin','master')
    db=str(tmp_path/'l.db'); c=Channel(db,keys=KEYS,checkpoint_key='cp-secret')
    c.submit(env()); cp=c.checkpoint()
    sha=push_anchor(str(repo),'channel/anchors/checkpoint.json',cp)
    assert len(sha)==40
    # fresh clone = independent read of anchor from remote
    clone=tmp_path/'clone'
    subprocess.run(['git','clone',str(bare),str(clone)],check=True,capture_output=True)
    assert read_anchor(str(clone),'channel/anchors/checkpoint.json','origin/master')==cp
    assert verify_against_anchor(c,str(clone),'channel/anchors/checkpoint.json')
    c.submit(env(2))  # growth past anchor still verifies (prefix)
    assert verify_against_anchor(c,str(clone),'channel/anchors/checkpoint.json')
    # rewrite anchored history locally -> detected against remote anchor
    import hashlib
    from protocol import canonical,content_hash
    body=json.loads(c.db.execute('SELECT body FROM ledger WHERE seq=1').fetchone()[0])
    body['payload']['objective']='rewritten'
    chain=hashlib.sha256(('0'*64+content_hash(body)).encode()).hexdigest()
    c.db.execute('UPDATE ledger SET body=?,hash=? WHERE seq=1',(canonical(body).decode(),chain))
    assert not verify_against_anchor(c,str(clone),'channel/anchors/checkpoint.json')
