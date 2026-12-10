# PostgreSQL V2
NOT RUN/BLOCKED：AMOS_PG_TEST_URL 缺失时 PG 测试明确 skip（18 skipped 含 PG），无 SQLite 回退；conftest 输出 dialect。已备 dialect 断言、migration 001→006→005→006、schema 表检查。身份/IDOR/并发/outbox PG 覆盖待 CI 解锁后实测，不宣称通过。
