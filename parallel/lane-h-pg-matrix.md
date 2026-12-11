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
