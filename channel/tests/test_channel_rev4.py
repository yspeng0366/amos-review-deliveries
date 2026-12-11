import sys,os,json,subprocess,threading,time,pytest
sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..'))
from protocol import Channel,sign,ProtocolError
from watcher import Watcher,CrashInjected
from executor import DurableExecutor,StaleFencing,subprocess_executor
from anchor import push_anchor,read_anchor,verify_against_anchor
KEYS={'chatgpt':'k-gpt','muse':'k-muse','admin':'k-admin'}
def env(i=1,objective='x'):
    e=dict(schema_version='1.0',kind='task',id=f'task{i}',nonce=f'nonce-task-{i:012d}',
           idempotency_key=f'key-task-{i}',actor='chatgpt',
           created_at='2026-12-11T12:00:00+08:00',payload={'objective':objective})
    e['signature']=sign(e,KEYS['chatgpt']); return e
EX=os.path.join(os.path.dirname(__file__),'..','executor.py')
def run_ex(db,key,fencing,crash=None):
    a=[sys.executable,EX,db,key,str(fencing)]+([crash] if crash else [])
    return subprocess.run(a,capture_output=True,text=True)

def test_executor_process_crash_windows(tmp_path):
    db=str(tmp_path/'ex.db')
    # crash before commit: effect+idem rolled back, retry in new process works once
    assert run_ex(db,'k1',1,'before_commit').returncode==70
    assert DurableExecutor(db).effect_count('k1')==0
    assert run_ex(db,'k1',2).returncode==0
    assert DurableExecutor(db).effect_count('k1')==1
    # crash after commit, response lost: retry returns stored, no second effect
    assert run_ex(db,'k2',1,'after_commit').returncode==71
    r=run_ex(db,'k2',2); assert r.returncode==0 and json.loads(r.stdout)['result']=='done'
    assert DurableExecutor(db).effect_count('k2')==1

def test_executor_concurrent_same_key_and_stale_fencing(tmp_path):
    db=str(tmp_path/'ex.db'); rs=[]
    ts=[threading.Thread(target=lambda: rs.append(run_ex(db,'k',5).returncode)) for _ in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert rs==[0]*8 and DurableExecutor(db).effect_count('k')==1
    assert run_ex(db,'k',4).returncode==3  # stale fencing rejected by executor
    with pytest.raises(StaleFencing): DurableExecutor(db).execute('k',3)

def test_watcher_real_executor_restart(tmp_path):
    inbox=tmp_path/'in'; outbox=tmp_path/'out'; inbox.mkdir()
    (inbox/'a.json').write_text(json.dumps(env()))
    exdb=str(tmp_path/'ex.db'); db=str(tmp_path/'w.db')
    w=Watcher(str(inbox),str(outbox),db,KEYS,subprocess_executor(exdb),
              owner='w1',lease_seconds=0.05,crash_at='after_executor')
    with pytest.raises(CrashInjected): w.poll_once()
    time.sleep(0.08)
    # watcher AND executor are fresh processes/objects; only durable DBs remain
    w2=Watcher(str(inbox),str(outbox),db,KEYS,subprocess_executor(exdb),owner='w2',lease_seconds=5)
    assert w2.poll_once()==['a.json']
    assert DurableExecutor(exdb).effect_count('key-task-1')==1

def test_same_name_new_content_not_skipped(tmp_path):
    inbox=tmp_path/'in'; outbox=tmp_path/'out'; inbox.mkdir()
    db=str(tmp_path/'w.db'); exdb=str(tmp_path/'ex.db')
    (inbox/'a.json').write_text(json.dumps(env(1)))
    w=Watcher(str(inbox),str(outbox),db,KEYS,subprocess_executor(exdb),owner='w1')
    assert w.poll_once()==['a.json']
    (inbox/'a.json').write_text(json.dumps(env(2)))  # same name, new task
    assert w.poll_once()==['a.json']
    assert DurableExecutor(exdb).effect_count()==2

def _repo(tmp_path):
    bare=tmp_path/'remote.git'; repo=tmp_path/'repo'; repo.mkdir()
    subprocess.run(['git','init','--bare',str(bare)],check=True,capture_output=True)
    for a in [['init','-b','master'],['config','user.email','t@t'],['config','user.name','t'],
              ['remote','add','origin',str(bare)]]:
        subprocess.run(['git','-C',str(repo)]+a,check=True,capture_output=True)
    (repo/'README').write_text('x')
    subprocess.run(['git','-C',str(repo),'add','.'],check=True); subprocess.run(['git','-C',str(repo),'commit','-m','init'],check=True,capture_output=True)
    subprocess.run(['git','-C',str(repo),'push','origin','master'],check=True,capture_output=True)
    return bare,repo

def test_anchor_dedicated_ref_fresh_monotonic(tmp_path):
    bare,repo=_repo(tmp_path)
    c=Channel(str(tmp_path/'l.db'),keys=KEYS,checkpoint_key='cp-secret'); c.submit(env())
    # unrelated unpushed local commit must NOT ride along
    (repo/'secret.txt').write_text('local only')
    subprocess.run(['git','-C',str(repo),'add','.'],check=True)
    subprocess.run(['git','-C',str(repo),'commit','-m','local'],check=True,capture_output=True)
    push_anchor(str(repo),'channel/anchors/checkpoint.json',c.checkpoint())
    master=subprocess.run(['git','-C',str(bare),'show','master:secret.txt'],capture_output=True,text=True)
    assert master.returncode!=0  # not pushed
    anchor_tree=subprocess.run(['git','-C',str(bare),'ls-tree','-r','--name-only','channel-anchor'],
                               capture_output=True,text=True).stdout
    assert anchor_tree.strip()=='channel/anchors/checkpoint.json'
    # rollback refused; same seq idempotent
    c.submit(env(2)); push_anchor(str(repo),'channel/anchors/checkpoint.json',c.checkpoint())
    with pytest.raises(ProtocolError,match='rollback'):
        push_anchor(str(repo),'channel/anchors/checkpoint.json',{'seq':1,'hash':'a'*64,'signature':'b'*64})
    # stale clone reads fresh via fetch
    clone=tmp_path/'clone'; subprocess.run(['git','clone',str(bare),str(clone)],check=True,capture_output=True)
    c.submit(env(3)); push_anchor(str(repo),'channel/anchors/checkpoint.json',c.checkpoint())
    assert read_anchor(str(clone),'channel/anchors/checkpoint.json')['seq']==3
    assert verify_against_anchor(c,str(clone),'channel/anchors/checkpoint.json')

def test_anchor_fail_closed(tmp_path):
    bare,repo=_repo(tmp_path)
    with pytest.raises(ProtocolError,match='fail closed'):
        read_anchor(str(repo),'channel/anchors/checkpoint.json')

def test_strict_schema():
    c=Channel(keys=KEYS)
    for mutate in [lambda e:e.update(created_at='not-a-date'),
                   lambda e:e.update(signature='xyz'),
                   lambda e:e['payload'].update(objective=123),
                   lambda e:e['payload'].update(objective='x'*2001)]:
        e=env(); mutate(e)
        if e['signature']!='xyz': e['signature']=sign(e,KEYS['chatgpt'])
        with pytest.raises(ProtocolError): c.submit(e)
