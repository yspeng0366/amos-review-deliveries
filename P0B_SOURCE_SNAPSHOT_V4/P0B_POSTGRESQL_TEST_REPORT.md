# P0-B PostgreSQL 测试报告
状态：NOT RUN。原因：本机无 Docker/一次性 PG，GitHub Actions workflow push 受 token workflow scope 限制（BLOCKED）。已备 tests/test_p0b_postgres.py（migration 006 up/down/up，AMOS_PG_TEST_URL 门控）与 CI workflow（postgres:16/redis:7 service）。SQLite 结果不替代 PG 验收。
