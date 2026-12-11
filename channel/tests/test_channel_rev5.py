import sys,os,json,subprocess,threading,pytest
sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..'))
from protocol import sign
from watcher import Watcher,adapt_executor
from executor import DurableExecutor,StaleFencing
KEYS={'chatgpt':'k-gpt','muse':'k-muse','admin':'k-admin'}
EX=os.path.join(os.path.dirname(__file__),'..','executor.py')
def env():
    e=dict(schema_version='1.0',kind='task',id='task1',nonce='nonce-task-000000000001',
           idempotency_key='key-task-1',actor='chatgpt',
           created_at='2026-12-11T12:00:00+08:00',payload={'objective':'x'})
    e['signature']=sign(e,KEYS['chatgpt']); return e
def run_ex(db,key,fencing):
    return subprocess.run([sys.executable,EX,db,key,str(fencing)],
                          capture_output=True,text=True)

def test_fencing_replay_advances_max_then_old_owner_stale(tmp_path):
    """CH4-R4-1 exact sequence: 5 executes, 6 replays, 5 must be stale."""
    db=str(tmp_path/'ex.db')
    assert run_ex(db,'k',5).returncode==0
    r=run_ex(db,'k',6)
    assert r.returncode==0 and json.loads(r.stdout)['result']=='done'
    # persisted max advanced (fresh object/process view)
    assert DurableExecutor(db).db.execute(
        "SELECT fencing FROM executions WHERE idem='k'").fetchone()[0]==6
    assert run_ex(db,'k',5).returncode==3
    with pytest.raises(StaleFencing): DurableExecutor(db).execute('k',5)
    assert DurableExecutor(db).effect_count('k')==1

def test_fencing_advance_multiprocess_race(tmp_path):
    """Concurrent newer-owner replays: max ends at highest, old rejected."""
    db=str(tmp_path/'ex.db')
    assert run_ex(db,'k',5).returncode==0
    codes=[]
    def call(f): codes.append(run_ex(db,'k',f).returncode)
    ts=[threading.Thread(target=call,args=(f,)) for f in (6,7,6,7,8,6,7,8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    # Depending on scheduling, a lower token arriving after a higher one
    # is correctly stale (3); none may error otherwise or repeat effect.
    assert set(codes)<={0,3} and 0 in codes
    assert DurableExecutor(db).db.execute(
        "SELECT fencing FROM executions WHERE idem='k'").fetchone()[0]==8
    assert run_ex(db,'k',7).returncode==3
    assert run_ex(db,'k',5).returncode==3
    assert DurableExecutor(db).effect_count('k')==1

def _setup(tmp_path,executor):
    inbox=tmp_path/'in'; outbox=tmp_path/'out'; inbox.mkdir(exist_ok=True)
    (inbox/'a.json').write_text(json.dumps(env()))
    return Watcher(str(inbox),str(outbox),str(tmp_path/'w.db'),KEYS,executor,owner='w1')

def test_executor_internal_typeerror_no_second_call(tmp_path):
    """CH4-R4-2: side effect then TypeError -> exactly one call, fencing kept."""
    calls=[]
    def bad(env,key,fencing):
        calls.append((key,fencing))  # side effect recorded first
        raise TypeError('internal serialization bug')
    w=_setup(tmp_path,bad)
    with pytest.raises(TypeError,match='internal'):
        w.poll_once()
    assert calls==[('key-task-1',1)]  # never re-called, fencing not dropped

def test_legacy_executor_adapted_at_registration_only(tmp_path):
    calls=[]
    def legacy(env,key):
        calls.append(key); return 'done'
    adapted=adapt_executor(legacy)
    assert getattr(adapted,'legacy_executor',False) is True
    w=_setup(tmp_path,legacy)
    assert w.poll_once()==['a.json'] and calls==['key-task-1']
    # incompatible arity fails at construction, before any poll/side effect
    with pytest.raises(TypeError,match='executor must accept'):
        _setup(tmp_path,lambda env: 'done')
    with pytest.raises(TypeError,match='not callable'):
        adapt_executor(None)
