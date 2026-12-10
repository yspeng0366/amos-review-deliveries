pytest tests/test_review_bridge.py -q => 7 passed (SQLite)
PostgreSQL UNVERIFIED: 无 docker/postgres; 命令: DATABASE_URL=postgresql://... alembic upgrade head && pytest -q
