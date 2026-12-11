"""Zero-cost P1 reliability: gaps beyond Rev5 (non-production).

Covers: expired-lease owner cannot commit even without takeover; fencing
E2E watcher+executor; envelope id is immutable identity; executor same-key
different-intent conflict; anchor concurrent writers + strict fields;
schema tz/charset/blocker caps.
"""
import sys,os,json,subprocess,threading,time,pytest
sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..'))
from protocol import Channel,sign,ProtocolError,validate_envelope
from watcher import Watcher
from executor import DurableExecutor,StaleFencing,subprocess_executor
from anchor import push_anchor,read_anchor
KEYS={'chatgpt':'k-gpt','muse':'k-muse','admin':'k-admin'}
EX=os.path.join(os.path.dirname(__file__),'..','executor.py')
def env(i=1,objective='x',**kw):
    e=dict(schema_version='1.0',kind='task',id=f'task{i}',nonce=f'nonce-task-{i:012d}',
           idempotency_key=f'key-task-{i}',actor='chatgpt',
           created_at='2026-12-11T12:00:00+08:00',payload={'objective':objective})
    e.update(kw); e['signature']=sign(e,KEYS[e['actor']]); return e
def run_ex(db,key,fencing,crash=None):
    a=[sys.executable,EX,db,key,str(fencing)]+([crash] if crash else [])
    return subprocess.run(a,capture_output=True,text=True)

# 1 executor persistent idempotency (process restart / lost response / concurrency)
def test_executor_restart_lost_response_and_conflict(tmp_path):
    db=str(tmp_path/'ex.db')
    assert run_ex(db,'k',1,'after_commit').returncode==71  # effect done, response lost
    r=run_ex(db,'k',1)  # fresh process replay
    assert r.returncode==0 and json.loads(r.stdout)['result']=='done'
    assert DurableExecutor(db).effect_count('k')==1
    # same key, different intent must not silently alias the stored effect
    with pytest.raises(Exception,match='(?i)conflict|different'):
        DurableExecutor(db).execute('k',2,detail='other-effect')
    assert DurableExecutor(db).effect_count('k')==1
    with pytest.raises(Exception):
        DurableExecutor(db).execute('k2',0)  # fencing must be positive

def test_executor_concurrent_same_key_multiprocess(tmp_path):
    db=str(tmp_path/'ex.db'); codes=[]
    ts=[threading.Thread(target=lambda:codes.append(run_ex(db,'k',1).returncode))
        for _ in range(10)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert codes==[0]*10 and DurableExecutor(db).effect_count('k')==1

# 2 fencing end-to-end
def test_expired_lease_owner_cannot_commit_without_takeover(tmp_path):
    inbox=tmp_path/'in'; outbox=tmp_path/'out'; inbox.mkdir()
    (inbox/'a.json').write_text(json.dumps(env()))
    w=Watcher(str(inbox),str(outbox),str(tmp_path/'w.db'),KEYS,
              lambda e,k,f:'done',owner='w1',lease_seconds=0.05)
    import hashlib
    chash=hashlib.sha256((inbox/'a.json').read_bytes()).hexdigest()
    fencing=w._claim('a.json',chash); assert fencing==1
    time.sleep(0.08)  # lease expired, nobody took over
    with pytest.raises(ProtocolError,match='fencing|lease'):
        w._transition('a.json',fencing,'executed','{}',chash)

def test_fencing_e2e_takeover_old_owner_blocked_everywhere(tmp_path):
    inbox=tmp_path/'in'; outbox=tmp_path/'out'; inbox.mkdir()
    (inbox/'a.json').write_text(json.dumps(env()))
    exdb=str(tmp_path/'ex.db'); db=str(tmp_path/'w.db')
    calls=[]
    def slow_exec(e,k,f):
        calls.append(f)
        return subprocess_executor(exdb)(e,k,f)
    w1=Watcher(str(inbox),str(outbox),db,KEYS,slow_exec,owner='w1',
               lease_seconds=0.05,crash_at='after_executor')
    with pytest.raises(Exception): w1.poll_once()  # effect done, result not stored
    time.sleep(0.08)
    w2=Watcher(str(inbox),str(outbox),db,KEYS,slow_exec,owner='w2',lease_seconds=5)
    assert w2.poll_once()==['a.json']  # takeover fencing=2, executor dedupes
    assert calls==[1,2] and DurableExecutor(exdb).effect_count('key-task-1')==1
    # old owner: watcher transition and executor both reject fencing=1
    import hashlib
    chash=hashlib.sha256((inbox/'a.json').read_bytes()).hexdigest()
    with pytest.raises(ProtocolError): w1._transition('a.json',1,'executed','{}',chash)
    assert run_ex(exdb,'key-task-1',1).returncode==3

# 3 task identity immutable
def test_envelope_id_immutable_identity(tmp_path):
    c=Channel(str(tmp_path/'l.db'),keys=KEYS)
    assert c.submit(env(1))['status']=='accepted'
    assert c.submit(env(1))['status']=='replay_ok'  # identical replay
    # same id, new nonce/idem/content = different task version masquerading
    e2=env(1,objective='y'); e2['nonce']='nonce-task-999999999999'
    e2['idempotency_key']='key-other'; e2['signature']=sign(e2,KEYS['chatgpt'])
    with pytest.raises(ProtocolError,match='id'):
        c.submit(e2)
    # same review id pointing at a different delivery_sha likewise
    def review(sha,nonce,idem):
        e=dict(schema_version='1.0',kind='review',id='rev1',nonce=nonce,
               idempotency_key=idem,actor='chatgpt',
               created_at='2026-12-11T12:00:00+08:00',
               payload={'verdict':'PASS','delivery_sha':sha,'blockers':[]})
        e['signature']=sign(e,KEYS['chatgpt']); return e
    assert c.submit(review('a'*40,'nonce-rev-000000000001','key-rev-1'))['status']=='accepted'
    with pytest.raises(ProtocolError,match='id'):
        c.submit(review('b'*40,'nonce-rev-000000000002','key-rev-2'))

# 4 git anchor
def _repo(tmp_path,name='repo'):
    bare=tmp_path/'remote.git'; repo=tmp_path/name; repo.mkdir()
    if not bare.exists():
        subprocess.run(['git','init','--bare',str(bare)],check=True,capture_output=True)
    for a in [['init','-b','master'],['config','user.email','t@t'],
              ['config','user.name','t'],['remote','add','origin',str(bare)]]:
        subprocess.run(['git','-C',str(repo)]+a,check=True,capture_output=True)
    return bare,repo
def test_anchor_concurrent_writers_one_wins(tmp_path):
    bare,repo=_repo(tmp_path)
    _,repo2=_repo(tmp_path,'repo2')
    cp=lambda seq,h:{'seq':seq,'hash':h,'signature':'c'*64}
    push_anchor(str(repo),'channel/checkpoint.json',cp(1,'a'*64))
    results={}
    def push(name,r,h):
        try: results[name]=('ok',push_anchor(str(r),'channel/checkpoint.json',cp(2,h)))
        except Exception as e: results[name]=('err',str(e))
    ts=[threading.Thread(target=push,args=('r1',repo,'b'*64)),
        threading.Thread(target=push,args=('r2',repo2,'d'*64))]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(v[0] for v in results.values())==['err','ok']
    cur=read_anchor(str(repo),'channel/checkpoint.json')
    assert cur['seq']==2 and cur['hash'] in ('b'*64,'d'*64)
    # monotonic advance still works from the loser clone after fetch
    push_anchor(str(repo2),'channel/checkpoint.json',cp(3,'e'*64))
    assert read_anchor(str(repo),'channel/checkpoint.json')['seq']==3
    tree=subprocess.run(['git','-C',str(bare),'ls-tree','-r','--name-only','channel-anchor'],
                        capture_output=True,text=True).stdout
    assert tree.strip()=='channel/checkpoint.json'
def test_anchor_strict_checkpoint_fields(tmp_path):
    bare,repo=_repo(tmp_path)
    for bad in [{'seq':True,'hash':'a'*64,'signature':'c'*64},
                {'seq':-1,'hash':'a'*64,'signature':'c'*64},
                {'seq':1,'hash':'xyz','signature':'c'*64},
                {'seq':1,'hash':'a'*64,'signature':'nope'}]:
        with pytest.raises(ProtocolError):
            push_anchor(str(repo),'channel/checkpoint.json',bad)

# 5 schema
def test_schema_tz_charset_blocker_caps():
    for mutate in [lambda e:e.update(created_at='2026-12-11T12:00:00'),  # naive tz
                   lambda e:e.update(id='bad id/with slash'),
                   lambda e:e.update(idempotency_key='bad key!')]:
        e=env(); mutate(e); e['signature']=sign(e,KEYS['chatgpt'])
        with pytest.raises(ProtocolError): validate_envelope(e)
    e=dict(schema_version='1.0',kind='review',id='rev1',nonce='nonce-rev-000000000001',
           idempotency_key='key-rev-1',actor='chatgpt',
           created_at='2026-12-11T12:00:00+08:00',
           payload={'verdict':'REVISE','delivery_sha':'a'*40,
                    'blockers':[f'B{i}' for i in range(101)]})
    e['signature']=sign(e,KEYS['chatgpt'])
    with pytest.raises(ProtocolError): validate_envelope(e)
