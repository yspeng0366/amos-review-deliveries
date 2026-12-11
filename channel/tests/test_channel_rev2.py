import sys,os,json,multiprocessing,pytest
sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..'))
from protocol import Channel,sign,ProtocolError
from watcher import Watcher
KEYS={'chatgpt':'k-gpt','muse':'k-muse','admin':'k-admin'}
def env(i=1,actor='chatgpt',**kw):
    e=dict(schema_version='1.0',kind='task',id=f't{i}',nonce=f'nonce-{i:016d}',
           idempotency_key=f'key-{i}',actor=actor,created_at='2026-12-11T12:00:00+08:00',
           payload=dict(objective='do x'))
    e.update(kw); e['signature']=sign(e,KEYS[actor]); return e
def test_forged_admin_and_tamper():
    c=Channel(keys=KEYS)
    e=env(actor='admin'); e['signature']=sign(e,'k-gpt')  # wrong key for admin
    with pytest.raises(ProtocolError): c.submit(e)
    e2=env(); e2['payload']['objective']='evil'  # tamper after sign
    with pytest.raises(ProtocolError): c.submit(e2)
    assert c.submit(env())['status']=='accepted'
    with pytest.raises(ProtocolError): c.submit(env(id='t9',idempotency_key='k9'))  # replay nonce, valid sig
def _worker(db,i):
    c=Channel(db,keys=KEYS); c.submit(env(i))
def test_concurrent_append_unique_chain(tmp_path):
    db=str(tmp_path/'l.db'); Channel(db,keys=KEYS)
    ps=[multiprocessing.Process(target=_worker,args=(db,i)) for i in range(1,17)]
    [p.start() for p in ps]; [p.join() for p in ps]
    assert all(p.exitcode==0 for p in ps)
    c=Channel(db,keys=KEYS); assert c.head()['seq']==16; assert c.verify_chain()
def test_checkpoint_detects_rewrite(tmp_path):
    db=str(tmp_path/'l.db'); c=Channel(db,keys=KEYS,checkpoint_key='cp-secret')
    c.submit(env()); cp=c.checkpoint(); assert c.verify_chain(cp)
    # attacker rewrites whole chain consistently but lacks checkpoint key
    import hashlib,sqlite3
    from protocol import canonical,content_hash
    body=json.loads(c.db.execute('SELECT body FROM ledger').fetchone()[0])
    body['payload']['objective']='rewritten'
    # re-sign with stolen? no: keep old sig; recompute chain hash
    h=content_hash(body); chain=hashlib.sha256(('0'*64+h).encode()).hexdigest()
    c.db.execute('UPDATE ledger SET body=?,hash=?',(canonical(body).decode(),chain))
    assert c.verify_chain()  # internal chain consistent
    assert not c.verify_chain(cp)  # anchor detects rewrite
def test_watcher_e2e_restart_no_reexec(tmp_path):
    inbox=tmp_path/'in'; outbox=tmp_path/'out'; inbox.mkdir()
    (inbox/'a.json').write_text(json.dumps(env()))
    calls=[]
    w=Watcher(str(inbox),str(outbox),str(tmp_path/'w.db'),KEYS,
              lambda e,k:(calls.append(e['id']),'done')[1],
              checkpoint_path=str(tmp_path/'cp.json'),checkpoint_key='cp')
    assert w.poll_once()==['a.json']; assert calls==['t1']
    assert json.loads((outbox/'a.json').read_text())['kind']=='result'
    w2=Watcher(str(inbox),str(outbox),str(tmp_path/'w.db'),KEYS,lambda e,k:calls.append('again'))
    assert w2.poll_once()==[] and calls==['t1']
    assert (tmp_path/'cp.json').exists()
def test_payload_schema():
    c=Channel(keys=KEYS); e=env(); e['payload']['evil']=1; e['signature']=sign(e,KEYS['chatgpt'])
    with pytest.raises(ProtocolError): c.submit(e)
