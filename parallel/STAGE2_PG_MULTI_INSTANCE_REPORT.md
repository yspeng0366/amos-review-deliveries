# Stage 2 — 隔离 PostgreSQL 与多实例验证报告（2026-12-11）

**状态：** PARTIAL（待复审）；非生产、一次性隔离 PG、合成身份/数据，未改生产、未注入密钥、未部署。
**基线：** Stage 1 Rev7 PASS（review `6ec8e74f8cdf5cf1473f7885a30d0bd79b91a491`）。
**任务书：** `REVIEWS/NEXT_STAGE_TASKBOOK_20261211.md` Stage 2。

## 环境（一次性、已 teardown）
- PostgreSQL 16.2，pgserver 0.1.4 自带二进制（复用 `amos-parallel/pg-rerun/pylibs` 先例），全新 initdb（UTF8、trust、runuser nobody），`127.0.0.1:54339`，data 在 `/tmp/amos-stage2-pg/data`。
- 库：`amos_h3_test`（PG 矩阵）、`amos_integration_test`（集成链）、`amos_stage2_test`（多实例）、`amos_stage2_startup_test`/`amos_stage2_mig_test`（并发启动/迁移新鲜库）。无真实凭据、无生产 endpoint、无真实 OAuth 账号。
- 实现树：`amos-frr-wt`（含 multi-replica 共享后端 `8c20d61` 合并后代码）；Python 3.12.3、pytest 9.2.0。
- Schema：alembic head `008`；migration 文件 sha256 见文末。Gateway 共享表 `gw_*` 由 `PgBackend` DDL 创建。
- Teardown：`pg_ctl -m fast stop` exit 0，`/tmp/amos-stage2-pg` 已删，端口 54339 已关（`evidence/teardown.txt`）。

## 实测结果（交付方实跑，raw 见 evidence）
1. **PG 矩阵复现**（六文件：postgres_integration/p0b/p0c/p0c2/p0c2_pg_bound/pg12_crash_recovery）：**27 passed EXIT=0**（180.07s，`evidence/stage2_pg_matrix.txt`）。
2. **集成链 PG 版**（PG conftest 变体 `evidence/stage2_integration_conftest.py`，身份/权限→Gateway OAuth+七工具→建任务→claim/ack/progress/artifact/result→读回→隔离→审计；取消/租约接管/410）：**2 passed EXIT=0**（`evidence/stage2_integration_pg.txt`）。
3. **双实例真 TCP 同共享后端**：既有 `test_multi_replica.py` 4 项（OAuth A 签发 B 兑换、refresh 轮换+重用家族吊销、会话 A 建 B 用+事件重放+DELETE 全副本失效、限流跨副本计数、限流并发恰好 limit、容量竞态 MR-R1-1 两项）+ 新增 Stage 2 13 项，合计 **17 passed EXIT=0**（`evidence/stage2_multi_instance.txt`）。
4. **回归**（Gateway 全套+platform+integration）：**66 passed EXIT=0**（`evidence/stage2_regression.txt`），与合并后基线一致。

## 新增 Stage 2 测试（`stage2/test_stage2_pg_multi_instance.py`，13 项）
- 并发 session ownership：双 store 同 sid 并发 create 恰一胜（败者 UniqueViolation，胜者 principal 全副本一致）；双 store 并发 emit 25+25，seq 恰为 1..50 无重无缺；delete vs emit 竞态 20 轮，emit 或先落或 KeyError，事后 get/events_after 全副本皆无、永不复活。
- 合成 OAuth 状态协调：code 并发 pop 10 线程恰一得；refresh 并发轮换恰一 `ok`、另一 `reuse` 且家族全副本吊销（fail-closed，无 split-brain）。
- 限流协调：既有 multi-replica 覆盖（跨副本计数 `[200,200,200,429]`、20 线程恰 5 放行、容量竞态）。
- Lease 过期：claim 后强制过期，另一实例 adjudicate 回收（=1），第二 principal 重 claim fencing 单调递增，旧 lease validate 被拒（404/409/410），新 lease 校验通过。
- 重复提交：双引擎并发同 principal+claim_request_id 返回逐字相同响应、claim_count=1；并发同 owner+idempotency_key 建任务恰一成一 IntegrityError、库中恰 1 行；双引擎并发 claim 同一任务恰一 owner、claim_count=1。
- 进程重启：真实 Gateway 子进程（uvicorn+PgBackend）tools/list 200 后 SIGKILL，同端口重启后同一 token+session 仍 200/7 工具（状态全在共享后端，无本地状态依赖）。
- 并发 migration/startup：新鲜库 3 进程并发 `alembic upgrade head` 全 exit 0、head=008、表数≥15，且 downgrade base→upgrade head 可逆；新鲜库 8 线程并发 `PgBackend` 初始化全成功、表立即可用。
- 断连恢复：`pg_terminate_backend` 杀掉该库全部其他连接后，gateway store 已提交 seq 不丢且可续 emit，Hub 引擎（pool_pre_ping）claim 正常完成。

## 本阶段发现并修复的两个并发启动缺陷
1. `app/gateway_shared.py` `PgBackend.__init__`：`CREATE TABLE IF NOT EXISTS` 在 PG 并发下非竞态安全——8 线程并发初始化 7 个死于 `duplicate key pg_type_typname_nsp_index (gw_codes)`。修复：DDL 前取 `pg_advisory_xact_lock(hashtext('amos_gw_ddl'))` 串行化，后到者见表已存在 no-op。修复后 8/8 成功（测试 `test_concurrent_pgbackend_startup_fresh_db`）。
2. `migrations/env.py` `run_migrations_online`：双进程并发 `alembic upgrade head` 一方死于 DDL 竞态（alembic_version/建表重复）。修复：PG 上先取 session 级 `pg_advisory_lock(hashtext('amos_alembic_migration'))`，迁移后显式 unlock；败者等待后见 head no-op。修复后 3 进程并发全 exit 0（测试 `test_concurrent_migration_fresh_db`）。
两处修复均只加锁、不改语义；SQLite 路径不受影响（env.py 仅 PG 分支加锁）。

## 验收判据对照
- PG 测试从干净环境通过、run-bound raw 证据齐（命令/版本/exit 在各 evidence 文件头）：是。
- 双实例共享状态唯一权威，已覆盖场景无重复副作用、无 split-brain lease、无已提交更新丢失：是（session/OAuth/限流/lease/重复提交/重启/断连均有实测）。
- migration/startup 并发与回滚有明确测试：是（并发 upgrade、downgrade→upgrade、并发 PgBackend 启动）。
- 设施可销毁且已 teardown；无生产 endpoint/真实 OAuth：是。

## 边界与已知限制
- 并发重复 refresh 按既有语义判 reuse 并吊销家族（fail-closed）；客户端须串行化 refresh，本阶段以测试钉住该语义，未改。
- 跨主机（不同物理机）未测：双实例为同机不同进程/端口/连接、真 TCP、无共享内存；跨主机差异仅网络延迟/分区，未在本阶段声称。
- SSE live 订阅仍进程本地（socket 不可迁移），跨副本靠共享事件表轮询（既有 multi-replica 结论不变）。
- 整体仍 PARTIAL：Stage 2 PASS 不构成 Stage 3/4 或生产授权；生产接线（gateway_main 传 shared_backend、DSN 注入、副本/LB、TTL 定时清理）仍待单独授权。

## 文件哈希（sha256）
- migrations/versions/001_initial.py `a7ade984bdbdda11329768cb4b4b4368cb7c3a9ca3a0d7828a84a3994ac8eecd`
- migrations/versions/002_tasks.py `e77c2b35278fdaf0cf8c249210d20e00181eee370ce6ae4ab09f36408d247bb6`
- migrations/versions/003_turns_dispatches.py `fa1859c66291553151b186aaab3b1cc7fb6c0112321a4e55e65681c46dad1f3d`
- migrations/versions/004_conversation_locks.py `1dae64eda4d94a0436343144dbf75b1c4bd316c27d3f5dbe41f9110fc08e85ad`
- migrations/versions/005_submitted_ms_bigint.py `d6183c44657c15dea000dc99df3f08aa7e9f7be8efffff44240feb3398f5a39b`
- migrations/versions/006_p0b_identity.py `17b034436655a077ed17bfc96ce64205bbfa36ad88b1526f6af04efc2e46a875`
- migrations/versions/007_p0c_claim.py `a62a93ce1f4cea97ba007be94b5cc049f1f689ca76c6a322b4177c61ac8f0de4`
- migrations/versions/008_p0c2_artifacts.py `a0da977b85991c5c258bc8743cd4755987ea01b2367bc948d54d801e81bd543b`
- app/gateway_shared.py（修复后）`3a1ad0ed9273c52a9701620391a6df8ed15e07ba46cdf4c51f5a6f0517669786`
- migrations/env.py（修复后）`7f97f7cbb4cab5d2d3ebd6c0f487b04b618db900f091e94f0fbd2d73d5143108`
- tests/test_stage2_pg_multi_instance.py `681e29b86cb608a981c4b739c718e67393059cf73e0679d61786611900ea1731`

## Revision 2（关 S2-R1-1/S2-R1-2，verdict d4d510b）
- 执行绑定：source commit `766a598cc3c3027ad414552d191ba9decf5f680e`（amos-frr-wt），执行时工作树仅三处 Stage2 改动（gateway_shared/migrations env/新测试，哈希见 manifest）；完整 manifest `evidence/MANIFEST_STAGE2_REV2.sha256`（68 条：app 全量、migrations 全量、18 个执行测试文件含六 PG 矩阵模块与 test_multi_replica、integration_pg 源）；每 raw log 映射见 `evidence/stage2_run_binding.txt`。原始 raw 未改写。
- Teardown 补充：`evidence/stage2_teardown_supplement.txt`，`test ! -e /tmp/amos-stage2-pg` exit=0。

## Revision 3（关 S2-R1-1 剩余验证缺口，verdict c13b5b2）
- 源码快照已入交付仓：manifest 68 条中 `impl/...` 全部文件实体随本交付提交，`sha256sum -c evidence/MANIFEST_STAGE2_REV2.sha256` 可独立复算（交付方实测 68/68 OK）。
- 每 raw log 加密绑定：`evidence/stage2_log_binding_rev3.txt` 逐条给出 log sha256 + run_id + source_commit + manifest sha256。
- source_commit `766a598cc3c3027ad414552d191ba9decf5f680e` 为 impl 仓基线，三处 Stage2 delta 哈希见 run_binding；快照实体即执行源。
