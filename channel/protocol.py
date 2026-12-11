"""GitHub delivery-repo formal channel protocol (non-production).
Task/result envelopes with schema validation, hash-linked audit chain,
replay protection via nonce+idempotency registry, watcher scan trigger.
"""
import hashlib, json, re, sqlite3, time
SHA_RE=re.compile(r'^[0-9a-f]{40}$')
VERDICTS={'PASS','REVISE','NEEDS REVISION','FAIL','BLOCKED'}
KINDS={'task','delivery','review','cancel','result'}
class ProtocolError(ValueError): pass
def _req(env,fields):
    for f in fields:
        if f not in env or env[f] in (None,''): raise ProtocolError(f'missing {f}')
def validate_envelope(env):
    if not isinstance(env,dict): raise ProtocolError('envelope must be object')
    _req(env,['schema_version','kind','id','nonce','idempotency_key','actor','created_at','payload'])
    if env['schema_version']!='1.0': raise ProtocolError('schema_version')
    if env['kind'] not in KINDS: raise ProtocolError('kind')
    if env['actor'] not in ('chatgpt','muse','admin'): raise ProtocolError('actor')
    if not isinstance(env['payload'],dict): raise ProtocolError('payload')
    if len(str(env['nonce']))<16: raise ProtocolError('nonce too short')
    p=env['payload']
    if env['kind']=='review':
        _req(p,['verdict','delivery_sha'])
        if p['verdict'] not in VERDICTS: raise ProtocolError('verdict enum')
        if not SHA_RE.match(p['delivery_sha']): raise ProtocolError('delivery_sha format')
        for b in p.get('blockers',[]):
            if not re.match(r'^[A-Z][A-Z0-9_-]*$',str(b)): raise ProtocolError('blocker id format')
    if env['kind'] in ('task','delivery','result'):
        _req(p,['objective'] if env['kind']=='task' else ['summary'])
        if 'base_sha' in p and not SHA_RE.match(p['base_sha']): raise ProtocolError('base_sha format')
    if env['kind']=='cancel': _req(p,['target_id'])
    extra=set(env)-{'schema_version','kind','id','nonce','idempotency_key','actor','created_at','payload'}
    if extra: raise ProtocolError(f'unknown fields {extra}')
    return env
def canonical(env): return json.dumps(env,sort_keys=True,separators=(',',':')).encode()
def content_hash(env): return hashlib.sha256(canonical(env)).hexdigest()
class Channel:
    def __init__(self,db=':memory:'):
        self.db=sqlite3.connect(db); self.db.execute(
          'CREATE TABLE IF NOT EXISTS ledger(seq INTEGER PRIMARY KEY,hash TEXT,prev TEXT,nonce TEXT UNIQUE,idem TEXT UNIQUE,body TEXT)')
    def submit(self,env):
        validate_envelope(env); h=content_hash(env)
        row=self.db.execute('SELECT hash,body FROM ledger WHERE idem=?',(env['idempotency_key'],)).fetchone()
        if row:
            if content_hash(json.loads(row[1]))==h: return {'status':'replay_ok','hash':row[0]}
            raise ProtocolError('idempotency_key reuse with different content')
        if self.db.execute('SELECT 1 FROM ledger WHERE nonce=?',(env['nonce'],)).fetchone():
            raise ProtocolError('nonce replay')
        prev=self.db.execute('SELECT hash FROM ledger ORDER BY seq DESC LIMIT 1').fetchone()
        prev=prev[0] if prev else '0'*64
        chain=hashlib.sha256((prev+h).encode()).hexdigest()
        try:
            self.db.execute('INSERT INTO ledger(hash,prev,nonce,idem,body) VALUES(?,?,?,?,?)',
                (chain,prev,env['nonce'],env['idempotency_key'],canonical(env).decode()))
            self.db.commit()
        except sqlite3.IntegrityError as e: raise ProtocolError(f'replay: {e}')
        return {'status':'accepted','hash':chain,'prev':prev}
    def verify_chain(self):
        prev='0'*64
        for chain,p,body in self.db.execute('SELECT hash,prev,body FROM ledger ORDER BY seq'):
            if p!=prev: return False
            if hashlib.sha256((prev+content_hash(json.loads(body))).encode()).hexdigest()!=chain: return False
            prev=chain
        return True
def scan_inbox(files,seen):
    """Watcher trigger: return new valid envelope filenames not in seen."""
    out=[]
    for name,env in files.items():
        if name in seen: continue
        validate_envelope(env); out.append(name)
    return sorted(out)
