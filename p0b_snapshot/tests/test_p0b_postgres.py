import os, pytest
PG_URL = os.environ.get("AMOS_PG_TEST_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="AMOS_PG_TEST_URL not set (disposable PostgreSQL required); SQLite is not a substitute")

def test_pg_migration_006_up_down_up():
    from alembic import command
    from alembic.config import Config
    os.environ["DATABASE_URL"] = PG_URL
    cfg = Config("alembic.ini"); cfg.set_main_option("sqlalchemy.url", PG_URL)
    command.upgrade(cfg, "006"); command.downgrade(cfg, "005"); command.upgrade(cfg, "006")
