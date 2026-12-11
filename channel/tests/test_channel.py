import sys,os,copy,pytest
sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..'))
from protocol import Channel,validate_envelope,scan_inbox,ProtocolError,sign
KEYS={'chatgpt':'k-gpt','muse':'k-muse','admin':'k-admin'}
def env(**kw):
    e=dict(schema_version='1.0',kind='review',id='r1',nonce='n'*20,idempotency_key='k1',
           actor='chatgpt',created_at='2026-12-11T12:00:00+08:00',
           payload=dict(verdict='PASS',delivery_sha='a'*40,blockers=[]))
    e.update(kw); e['signature']=sign(e,KEYS.get(e['actor'],'x')); return e
def test_valid_and_chain():
    c=Channel(keys=KEYS); assert c.submit(env())['status']=='accepted'; assert c.verify_chain()
def test_verdict_enum_and_sha():
    with pytest.raises(ProtocolError): validate_envelope(env(payload=dict(verdict='OK',delivery_sha='a'*40)))
    with pytest.raises(ProtocolError): validate_envelope(env(payload=dict(verdict='PASS',delivery_sha='xyz')))
def test_replay_nonce_and_idem():
    c=Channel(keys=KEYS); c.submit(env())
    assert c.submit(env())['status']=='replay_ok'
    with pytest.raises(ProtocolError): c.submit(env(id='r2',idempotency_key='k2'))  # same nonce
    with pytest.raises(ProtocolError): c.submit(env(nonce='m'*20,payload=dict(verdict='REVISE',delivery_sha='a'*40)))
def test_unknown_field_and_actor():
    with pytest.raises(ProtocolError): validate_envelope(env(extra=1))
    with pytest.raises(ProtocolError): validate_envelope(env(actor='mallory'))
def test_watcher_scan_dedup():
    assert scan_inbox({'a.json':env(),'b.json':env(id='x')},{'a.json'})==['b.json']
def test_tamper_breaks_chain():
    c=Channel(keys=KEYS); c.submit(env()); c.db.execute("UPDATE ledger SET body=replace(body,'PASS','FAIL')"); c.db.commit()
    assert not c.verify_chain()
