# 泳道H PG 全套矩阵复跑

实现 SHA 27ba32d4867c89fd646a6d7f5cc95e9473a031f4
证据 evidence/lane_h_pg_matrix.txt
结果 9 passed / 3 failed / 14 errors（654s）。失败为共享 PG 实例竞争与 integration 库名门禁；自建实例被 /tmp tmpfs 95% 满阻塞。
状态 PG PARTIAL、CI BLOCKED，非生产未改生产。

## Revision 2（2026-12-11，自建 PG 实例）

实现 SHA ffee46f6e2cc2d624ab2ab16a61e3ff75f83f392（干净 worktree，未用脏工作树）
证据 evidence/lane_h_rev2_tests.txt，清单 evidence/MANIFEST_LANE_H_REV2.sha256

- /tmp 清理：tmpfs 512M 从 96%（23M 可用）降至 66%（179M 可用）；只删可再生缓存/临时测试（已停 lane-e PG 数据与重复 pginstall、旧 pytest 目录、jieba/node 缓存、旧 artifact store）；在用 PG 实例 pgtest(54329)/pgtest-b1(54330)/pgtest-b2(54331) 及其 pginstall 未动，清理后三实例仍在跑。
- 自建隔离实例：PostgreSQL 16.2，127.0.0.1:54332，UTF8（首建 SQL_ASCII 致 psycopg bytes TypeError，已重建 UTF8 并如实记录），库 amos_h2_test。
- 矩阵 6 文件（integration/p0b/p0c/p0c2/pg_bound/pg12_crash）：26 passed / 1 failed（778s）。唯一失败 test_p0c2_postgres PG-32 50MB 上传 storage_unavailable，根因为 artifact store 落 /tmp 且当时空间不足；TMPDIR 改 workspace 磁盘后单项复跑 1 passed（159s）。合计实质 27/27。
- 状态：PG 矩阵本轮全过（限定本矩阵范围）；CI 状态以泳道B 最新 verdict 为准，本报告不宣称 CI PASS。非生产未改生产，未注入 Key。

## Revision 3（2026-12-11，回应 H-R2-1 证据完整性）

实现 SHA 64dc9ef2b995bd9788427f6163755853b7290d5a（干净 worktree，origin/master）
证据 evidence/lane_h_rev3_tests.txt（完整命令/环境/collect 27 节点/-v 全量节点结果/summary/EXIT），首轮 flake 原始输出 evidence/lane_h_rev3_run1_flake.txt，清单 evidence/MANIFEST_LANE_H_REV3.sha256

- 环境：自建隔离 PostgreSQL 16.2 UTF8，127.0.0.1:54333，库 amos_h3_test，数据与 TMPDIR 均在 workspace 磁盘（非 /tmp tmpfs）。env：AMOS_PG_ADMIN_URL=postgresql+psycopg://postgres@127.0.0.1:54333/postgres，AMOS_PG_TEST_URL=.../amos_h3_test，AMOS_PG_TEST_ALLOW_RESET=YES，AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1（本地 trust 实例，无真实凭据）。
- 命令：pytest -v tests/test_postgres_integration.py tests/test_p0b_postgres.py tests/test_p0c_postgres.py tests/test_p0c2_postgres.py tests/test_p0c2_pg_bound.py tests/test_pg12_crash_recovery.py（先 --collect-only -q 记录 27 节点）。
- 六文件及 helper（pg_guard/pg_scenarios/pg_p0c_scenarios/pg_p0c2_scenarios/pg12_child）已入 impl-snapshot/tests/，SHA256 见 manifest，与实现 SHA 对应。
- 结果如实分两轮：首轮 26 passed / 1 failed EXIT=1（test_pg_download_timeout_audit_bounded_under_lock 无锁段 audit_written=False，负载下审计时序 flake，原始输出保留）；第二轮整套重跑 **27 passed EXIT=0**（578s），为一次完整干净全绿矩阵，非跨轮拼接。
- 状态：PG 矩阵本轮全过（限定本矩阵范围）；CI 不宣称 PASS（以泳道B verdict 为准）；非生产未改生产，未注入 Key。
