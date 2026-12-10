pytest tests/test_review_bridge.py -q => 7 passed (SQLite PASS)
PostgreSQL UNVERIFIED: 无可用 PG/CI; 复现: DATABASE_URL=postgresql+psycopg://... alembic upgrade head && pytest -q
