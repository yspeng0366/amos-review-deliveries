# PG 当前版本补跑报告（非生产隔离）

状态：PASS（PG 矩阵 + 集成链 PG 版均实测全绿）；项目整体仍 PARTIAL（真实 ChatGPT 平台连通、Cue 闭环、跨主机多副本仍 BLOCKED，未改生产、未注入 Manus Key、未部署）。

## 背景
全局集成验证复审 ff63986 PASS（限定本地），PG 本轮未重跑：隔离 PG 二进制在 VM 重启后丢失，集成链跑 SQLite，PG 证据沿用泳道 H Rev3（27 passed，实现 64dc9ef）。本轮按裁定在当前实现版本补跑。

## 环境恢复
- 实现 SHA：617368a0d5fc0a0d89f5b97800ab65ddb3fc5031（amos-fix-wt，含集成验证测试）
- PG：PostgreSQL 16.2，pgserver 0.1.4 自带二进制（pip --target 本地 pylibs，免费），全新隔离实例 data=amos-parallel/pg-rerun/data，127.0.0.1:54334，UTF8，runuser nobody 运行（root 不能跑 initdb）
- 库：amos_h3_test（矩阵）、amos_integration_test（集成链），trust 本地认证，无真实凭据

## 实测 1：PG 矩阵六文件
命令：pytest -v tests/test_postgres_integration.py tests/test_p0b_postgres.py tests/test_p0c_postgres.py tests/test_p0c2_postgres.py tests/test_p0c2_pg_bound.py tests/test_pg12_crash_recovery.py
环境：AMOS_PG_ADMIN_URL/AMOS_PG_TEST_URL 指向 127.0.0.1:54334，AMOS_PG_TEST_ALLOW_RESET=YES，AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1
结果：collect 27 节点，27 passed, EXIT=0（211.60s）。完整原始输出 evidence/pg_rerun_matrix.txt（含 collect 清单与逐项结果）。

## 实测 2：集成验证链 PG 版
集成测试原 conftest 强制 SQLite；本轮用 PG 版 conftest 变体（DATABASE_URL=postgresql+psycopg amos_integration_test，其余 fresh_db/seed 逻辑不变，变体文件 evidence/pg_rerun_integration_conftest.py）跑同一 test_integration_validation.py 全链（身份/权限→Gateway OAuth+七工具→建任务→claim/ack/progress/artifact/result→读回+哈希→隔离 404→审计；取消/租约接管/410）。
结果：2 passed, EXIT=0（6.15s）。原始输出 evidence/pg_rerun_integration.txt。
注：此前 35 passed 为集成链 2 项 + lane E/A/F/G/C 套件合计；本轮 PG 后端只跑集成链本体 2 项，lane 套件未在 PG 下重跑，如实标注。

## 结论
- PG 持久化：当前实现版本 617368a 实测 PASS（矩阵 27 + 集成链 2），不再沿用旧证据。
- 整体仍 PARTIAL：真实 ChatGPT 平台连通 BLOCKED、Cue 真实闭环 BLOCKED（未注入 Key）、跨主机多副本 BLOCKED、CI 独立核验 PARTIAL（私有仓边界不变）。
- 非生产：未改生产、未注入 Manus Key、未部署。
