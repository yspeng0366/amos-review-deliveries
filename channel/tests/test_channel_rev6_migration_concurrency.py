"""Zero-cost Rev2 lane C / C-1: concurrent first-upgrade ledger migration.

Review: REVIEWS/ZERO_COST_FOUR_LANE_REVIEW_20261211.md section 4, C-1.
Old Channel.__init__ read PRAGMA table_info and then ran an unconditional
ALTER TABLE ... ADD COLUMN env_id outside any transaction. Two processes
first-starting against an old-schema DB could both observe "no env_id"
and the second ALTER raised sqlite3.OperationalError: duplicate column
name: env_id (seen as PytestUnhandledThreadExceptionWarning in the P1
evidence run).

Deterministic interleaving used here: the parent holds BEGIN IMMEDIATE
(write lock) on the old-schema DB while both children start Channel().
Reads (PRAGMA) proceed under WAL, but any write (old code: the ALTER;
fixed code: BEGIN IMMEDIATE itself) blocks on busy_timeout. Releasing
the lock then forces exactly the racing interleaving:
  old code  -> both saw no env_id, second ALTER dies duplicate-column
               (these tests go red / expose the race);
  fixed code-> BEGIN IMMEDIATE serializes migration, the second process
               re-reads schema inside the transaction, sees env_id and
               no-ops. Both succeed.
"""
import sys,os,json,sqlite3,subprocess,threading,time
sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..'))
from protocol import Channel

CHAN_DIR=os.path.abspath(os.path.join(os.path.dirname(__file__),'..'))

def make_old_schema_db(path,rows=3):
    """Pre-env_id ledger, as left by the pre-migration code."""
    db=sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE ledger(seq INTEGER PRIMARY KEY,hash TEXT,prev TEXT,"
               "nonce TEXT UNIQUE,idem TEXT UNIQUE,body TEXT)")
    for i in range(1,rows+1):
        db.execute("INSERT INTO ledger(hash,prev,nonce,idem,body) VALUES(?,?,?,?,?)",
                   (f"{i:064x}","0"*64,f"nonce-{i}",f"key-{i}",
                    json.dumps({"id":f"task{i}"})))
    db.commit(); db.close()

def assert_migrated(path,rows=3):
    db=sqlite3.connect(path)
    cols=[r[1] for r in db.execute("PRAGMA table_info(ledger)")]
    assert "env_id" in cols
    got=[r[0] for r in db.execute("SELECT env_id FROM ledger ORDER BY seq")]
    assert got==[f"task{i}" for i in range(1,rows+1)],got
    idx=[r[1] for r in db.execute("PRAGMA index_list(ledger)")]
    assert "ledger_env_id" in idx
    db.close()

CHILD=(
 "import sys,os\n"
 "sys.path.insert(0,sys.argv[3])\n"
 "open(sys.argv[2],'w').write('ready')\n"
 "from protocol import Channel\n"
 "Channel(sys.argv[1])\n"
 "print('ok')\n"
)

def test_two_processes_concurrent_first_upgrade_old_schema(tmp_path):
    db=str(tmp_path/'ledger.db'); make_old_schema_db(db)
    holder=sqlite3.connect(db,isolation_level=None)
    holder.execute("PRAGMA busy_timeout=30000")
    holder.execute("BEGIN IMMEDIATE")  # write lock: forces the race window open
    procs=[]
    try:
        for i in range(2):
            ready=str(tmp_path/f'ready{i}')
            procs.append((ready,subprocess.Popen(
                [sys.executable,'-c',CHILD,db,ready,CHAN_DIR],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)))
        deadline=time.time()+30
        while not all(os.path.exists(r) for r,_ in procs):
            assert time.time()<deadline,"children did not start"
            time.sleep(0.02)
        time.sleep(1.0)  # both children now inside Channel(), blocked on write
    finally:
        holder.execute("COMMIT"); holder.close()
    for _,p in procs:
        out,err=p.communicate(timeout=60)
        assert p.returncode==0,f"child failed rc={p.returncode}\n{out}\n{err}"
        assert "duplicate column" not in err
    assert_migrated(db)

def test_threads_concurrent_first_upgrade_no_unhandled_exception(tmp_path):
    """Same interleaving in-process: regression for the
    PytestUnhandledThreadExceptionWarning in the P1 evidence."""
    db=str(tmp_path/'ledger.db'); make_old_schema_db(db)
    holder=sqlite3.connect(db,isolation_level=None)
    holder.execute("PRAGMA busy_timeout=30000")
    holder.execute("BEGIN IMMEDIATE")
    errors=[]; barrier=threading.Barrier(4)
    def run():
        try:
            barrier.wait(timeout=30); Channel(db)
        except BaseException as e:  # collected, asserted below: never unhandled
            errors.append(e)
    threads=[threading.Thread(target=run) for _ in range(4)]
    try:
        for t in threads: t.start()
        time.sleep(1.0)  # all threads inside Channel(), blocked on write
    finally:
        holder.execute("COMMIT"); holder.close()
    for t in threads: t.join(timeout=60)
    assert not any(t.is_alive() for t in threads)
    assert errors==[],errors
    assert_migrated(db)

def test_migration_reentrant_and_backfills_null_env_id(tmp_path):
    """Partial old migration (column added, backfill crashed) must heal:
    constructing Channel again backfills NULL env_id and is a no-op
    thereafter."""
    db=str(tmp_path/'ledger.db'); make_old_schema_db(db)
    raw=sqlite3.connect(db)
    raw.execute("ALTER TABLE ledger ADD COLUMN env_id TEXT")  # crash before backfill
    raw.commit(); raw.close()
    Channel(db); assert_migrated(db)
    Channel(db); assert_migrated(db)  # re-entrant: second construction no-op

def test_two_processes_concurrent_fresh_db(tmp_path):
    db=str(tmp_path/'fresh.db')
    procs=[subprocess.Popen([sys.executable,'-c',CHILD,db,
                             str(tmp_path/f'r{i}'),CHAN_DIR],
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
           for i in range(2)]
    for p in procs:
        out,err=p.communicate(timeout=60)
        assert p.returncode==0,f"child failed rc={p.returncode}\n{out}\n{err}"
    raw=sqlite3.connect(db)
    cols=[r[1] for r in raw.execute("PRAGMA table_info(ledger)")]
    assert "env_id" in cols; raw.close()
