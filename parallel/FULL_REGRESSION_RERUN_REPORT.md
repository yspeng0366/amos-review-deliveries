# 全套回归当前版复跑报告（非生产隔离）

状态：PARTIAL（438 passed / 1 failed / 1 skipped，失败项隔离单跑 PASS，判为并发负载下 flaky；项目整体仍 PARTIAL，未改生产、未注入密钥、未部署）。

## 基线与版本
- 实现 SHA：617368a0d5fc0a0d89f5b97800ab65ddb3fc5031（隔离 worktree，detached）
- 基线：CI 437 passed / 1 skipped（实现 733effe，run 48720321263）；617368a 新增集成链 2 项，故 collect 应为 440，实测 collect 440，一致。
- 平台连通车道新提交 7bfcdce 在本轮全套跑完后落地：其新测试 tests/test_platform_connectivity.py 单独实测 1 passed（evidence/platform_connectivity_test_rerun.txt）；7bfcdce 全套未重跑，如实标注（改动为工具描述/注解+instructions）。

## 环境与命令
- Python 3.12.3，pytest -v 全套（CI 口径 uv run pytest -q，本地 -v 留逐项）
- 隔离 PG 16.2（127.0.0.1:54334），AMOS_PG_TEST_ALLOW_RESET=YES，AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1；REDIS_URL 未设（本地无 redis，与 CI 差异如实标注，相关测试未因此失败）
- worktree 在 workspace 文件系统（首跑在 /tmp tmpfs 512M，同一失败项 storage_unavailable，证据 evidence/full_regression_rerun_run1_tmpfs.txt）

## 实测
- 全套：440 collect，438 passed, 1 failed, 1 skipped, EXIT=1（386.37s）。原始输出 evidence/full_regression_rerun.txt（含 collect 清单与逐项结果）。
- 失败项：tests/test_p0c2_rev2.py::test_http_memory_bound_50mb_and_concurrent。两跑失败点不同（首跑 text 上传 503 storage_unavailable；二跑并发 4 上传其一 500），同机多车道并行负载下出现。
- 隔离单跑该项：1 passed, EXIT=0（20.61s，evidence/full_regression_memory_bound_single.txt）。判 flaky（并发/资源敏感），非确定性回归；不掩盖：全套 EXIT=1 如实记录。
- 平台连通新测试（7bfcdce）：1 passed, EXIT=0。

## 结论
- 无确定性回归：438/440 通过，唯一失败隔离复跑通过，失败形态两跑不一致。
- 整体仍 PARTIAL：真实 ChatGPT 平台连通、Cue 闭环等 BLOCKED 项不变；非生产，未改生产、未注入密钥。

## Revision 2（FRR-R1-1 关闭，2026-12-11）

状态：全套绿（448 passed / 1 skipped / EXIT=0）；项目整体仍 PARTIAL（平台连通 BLOCKED_BY_PLAN_FREE、Cue 闭环未注入、CI 独立核验 PARTIAL 不变）；非生产，未改生产、未注入密钥、未部署。测试未跳过、断言未降低，新增 4 项回归测试。

### 根因（实测，非 flaky 定性）
- 复现 harness（服务端日志落文件+捕获响应体，pytest Server helper 的 PIPE 丢弃正是原 500 无 traceback 的原因）：无负载 6 轮 24/24 全 201；加 CPU 负载后出现失败，服务端 traceback 为 `sqlalchemy.exc.OperationalError: (sqlite3.OperationalError) database is locked`，发生在 `principal_auth.authenticate` 的 credential SELECT（evidence/frr_r1_1_server_traceback.txt、evidence/frr_r1_1_repro_prefix_load.txt）。
- 机理：文件 SQLite 默认 rollback-journal，写者 commit 需 EXCLUSIVE 锁，并发读者（auth/lease SELECT）被锁出，busy_timeout（默认 5s，上传内绑剩余处理预算）过期后未捕获 OperationalError 裸 500 空 body；且上传把读事务横跨 50MB storage put 持有，加剧锁堆积。原失败 [500,201,201,201] 与此一致。

### 修复（实现 5cf4da166ce2154d44c23737c70d892bedd2771b，基于最终合并版 8c20d61，含平台连通+多副本，已推 amos-hub-impl master 并 ls-remote 回读）
- `app/db.py`：文件 SQLite 连接启用 WAL（读者不被单写者锁；内存库跳过）。
- `app/p0c_artifacts.py`：storage put 前结束读事务；最终写事务每 attempt 重新 validate lease+幂等键（put 期间过期/取消仍 deny 且清理已存字节，并发赢家 200 replay）；锁冲突（OperationalError/AuditUnavailable cause 链）在处理预算内有界重试，超预算 503 不裸 500。
- `app/api.py`：OperationalError 全局映射 503 `database_unavailable`（auth 等路径锁冲突亦然）。
- `tests/test_frr_r1_1.py` 新增 4 项：锁错误 cause 链识别、最终阶段锁失败重试后 201、超预算锁失败 503 非 500、WAL 读者不被写者锁。

### 压力验证（同 harness，4 路并发 50MB JSON）
- 修复后无负载 8 轮：32/32 全 201，spool 每轮空，server VmHWM 107244 kB（evidence/frr_r1_1_repro_fixed.txt）。
- 修复后 CPU 负载（3 busy-loop，load ~3.3）4 轮：15/16 全 201，唯一非 201 为契约内 503 `process_budget_exceeded`（audit_written=true），零 500、服务端日志零 "database is locked"，spool 每轮空（evidence/frr_r1_1_repro_fixed_load.txt）。极端负载下处理预算 10s 仍是契约边界，如实标注，不冒充无限负载全绿。
- 相关套件：test_p0c2_rev2/rev4/rev5/rev6 + test_frr_r1_1 共 42 passed。

### 最终合并版全套回归（FRR-R1-2 一并关闭）
- 实现 SHA：5cf4da166ce2154d44c23737c70d892bedd2771b（8c20d61 合并版 + 本修复；平台连通测试已在套内）。
- 环境：Python 3.12.3，隔离 PG 16.2（127.0.0.1:54334），AMOS_PG_TEST_ALLOW_RESET=YES，AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1，REDIS_URL 未设（与 CI 差异如实标注）。
- 实测：449 collect，448 passed, 1 skipped, EXIT=0（393.64s）。原始输出 evidence/full_regression_rerun_rev2.txt（含 collect 清单与逐项结果）。原失败项 test_http_memory_bound_50mb_and_concurrent 在套内 PASS。
- FRR-R1-3（CI 独立核验）不在本轮范围，维持 REPORTED SUCCESS / PARTIAL 边界。

## Revision 3（FRR-R1-1 中间件层关闭，2026-12-11）

状态：全套绿（450 passed / 1 skipped / EXIT=0）；项目整体仍 PARTIAL（平台连通 BLOCKED_BY_PLAN_FREE、Cue 闭环未注入、CI 独立核验 PARTIAL 不变）；非生产，未改生产、未注入密钥、未部署。测试未跳过、断言未降低，新增 2 项回归测试。

### 复审阻塞逐条关闭（REVIEWS/FULL_REGRESSION_RERUN_REVISION2_REVIEW_20261211.md）
1. 中间件层 503：`UploadAuthMiddleware` 预检块（authenticate/审计拒绝/限流检查）外层显式捕获 SQLAlchemy `OperationalError`，rollback 后返回结构化 503 `database_unavailable`（与 API 层契约一致）；session 在 finally 释放。该中间件位于 FastAPI 异常处理器外层，此前认证锁错误可裸 500，现已堵。
2. ASGI 层回归测试：`test_middleware_auth_lock_error_is_503_not_500` 让中间件内 `authenticate()` 抛 OperationalError（database is locked），经真实中间件栈断言客户端收到 503 + `database_unavailable` 稳定错误体，非 endpoint monkeypatch。
3. WAL engine 验证：`test_app_engine_file_sqlite_wal_and_memory_untouched` 子进程以 file SQLite DATABASE_URL 启动应用实际 engine，`PRAGMA journal_mode` 断言 `wal`；内存 SQLite 断言非 wal，未被意外切换。替代此前手动 PRAGMA 的语义测试作为钩子生效证据（原测试保留）。
4. 压力重跑：同四路并发条件，4 轮 × 4 并发 50MB JSON（真实 uvicorn、文件 SQLite）：16/16 全 201，spool 每轮空，server VmHWM 104544 kB（evidence/frr_r1_1_rev3_pressure.txt）。
5. 全套重跑：实现 766a598cc3c3027ad414552d191ba9decf5f680e（5cf4da1 + 本修复，已推 amos-hub-impl master 并 ls-remote 回读）；环境 Python 3.12.3、隔离 PG 16.2（127.0.0.1:54334）、REDIS_URL 未设（与 CI 差异如实标注）；451 collect，450 passed, 1 skipped, EXIT=0（410.49s，evidence/full_regression_rerun_rev3.txt）。Rev2 的 449 collect + 新增 2 项 = 451，口径一致。
- FRR-R1-3（CI 独立核验）不在本轮范围，维持 REPORTED SUCCESS / PARTIAL 边界。
