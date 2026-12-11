"""PG probe: Rev4 _bound_db_timeouts SET LOCAL lock bound under contention."""
import os, sys, time, pytest
ADMIN_URL = os.environ.get("AMOS_PG_ADMIN_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="no PG")

def test_pg_set_local_lock_bound():
    os.environ["AMOS_ALLOW_DESTRUCTIVE_TEST_DB"] = "1"
    sys.path.insert(0, "tests")
    from pg_guard import create_ephemeral, drop_ephemeral
    url, name = create_ephemeral(ADMIN_URL)
    try:
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        eng = create_engine(url)
        with eng.begin() as c:
            c.execute(text("CREATE TABLE probe (id int primary key)"))
            c.execute(text("INSERT INTO probe VALUES (1)"))
        # holder locks row
        holder = eng.connect(); ht = holder.begin()
        holder.execute(text("SELECT * FROM probe WHERE id=1 FOR UPDATE"))
        os.environ["DATABASE_URL"] = url
        # import bound helper from app (Rev4/5)
        import importlib, app.p0c_artifacts as art
        importlib.reload(art)
        Session = sessionmaker(bind=eng)
        db = Session()
        proc_start = time.monotonic() - (art.process_budget() - 1.0)
        rem = art._bound_db_timeouts(db, proc_start)
        assert 0 < rem <= 1100, rem
        t0 = time.monotonic()
        with pytest.raises(Exception):
            db.execute(text("SELECT * FROM probe WHERE id=1 FOR UPDATE"))
            db.commit()
        elapsed = time.monotonic() - t0
        assert elapsed < 2.5, elapsed
        db.rollback(); db.close()
        ht.rollback(); holder.close()
        # SET LOCAL expired: fresh session waits normally / succeeds after release
        db2 = Session()
        assert db2.execute(text("SELECT id FROM probe")).scalar() == 1
        db2.close()
        print(f"PG SET LOCAL lock bound probe PASS elapsed={elapsed:.2f}s")
    finally:
        drop_ephemeral(ADMIN_URL, name)
