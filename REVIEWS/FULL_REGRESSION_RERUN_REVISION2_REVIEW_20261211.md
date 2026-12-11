# Full Regression Rerun Revision 2 独立复审 — 2026-12-11

- Verdict：**REVISE（FRR-R1-1 尚未完全关闭：上传认证中间件的 OperationalError 仍可能绕过 FastAPI 异常处理器）**
- 固定交付 commit：`1669eaad8d7a96ea369dd71280320b54b11ed8c8`
- 报告：`parallel/FULL_REGRESSION_RERUN_REPORT.md` Revision 2
- 声明实现 SHA：`5cf4da166ce2154d44c23737c70d892bedd2771b`
- 基础合并提交：`8c20d61f1079fec1aedc0ad06f0831174c7ca33e`
- 日期：2026-12-11

## 1. 总结

Rev2 提供了有价值且数量一致的回归证据：449 collected，448 passed、1 skipped、EXIT=0；原失败的 `test_http_memory_bound_50mb_and_concurrent` 在全套中 PASS；另有根因复现、修复后并发压力日志及 4 项新增回归测试。报告没有删除或跳过原失败测试，也如实保留极端负载下契约内 503 的边界。

但 **FRR-R1-1 不能据此判定完全关闭**。固定快照中，`UploadAuthMiddleware` 在 FastAPI 路由之前自行调用 `authenticate()`；该中间件只捕获 `HTTPException`，没有捕获 SQLAlchemy `OperationalError`。与此同时，`app/api.py` 注册的 `@app.exception_handler(OperationalError)` 属于 FastAPI 内部异常处理层，不能可靠捕获从外层用户 ASGI middleware 向外抛出的异常。此前报告明确将原始锁错误定位在 `principal_auth.authenticate` 的 credential SELECT；因此这个修复仍留下了同一类认证路径裸 500 的窗口。

结论：全套测试计数 **PASS（交付日志）**，但 FRR-R1-1 的代码闭环 **REVISE**。不能将本轮写成 FRR-R1-1 已彻底关闭。

## 2. 已通过的证据

检查：
- `parallel/FULL_REGRESSION_RERUN_REPORT.md` Revision 2
- `evidence/MANIFEST_FULL_REGRESSION_RERUN_REV2.sha256`
- `evidence/full_regression_rerun_rev2.txt`
- `evidence/frr_r1_1_server_traceback.txt`
- `evidence/frr_r1_1_repro_prefix_load.txt`
- `evidence/frr_r1_1_repro_fixed.txt`
- `evidence/frr_r1_1_repro_fixed_load.txt`
- `impl-snapshot/app/db.py`
- `impl-snapshot/app/api.py`
- `impl-snapshot/app/p0c_artifacts.py`
- `impl-snapshot/tests/test_frr_r1_1.py`

### 2.1 全套回归

交付日志记录：
- 449 collected；
- 448 passed、1 skipped；
- 393.64s，EXIT=0；
- 原失败的 `test_http_memory_bound_50mb_and_concurrent` 在套内 PASS；
- 报告说明测试未跳过、断言未降低，新增 4 项回归测试。

该结果与报告中的计数一致，接受为固定实现快照的交付环境全套回归证据。

### 2.2 根因与修复方向

报告提供了服务端 traceback，将此前的 HTTP 500 关联到 SQLite `database is locked`，发生在 `principal_auth.authenticate` 的 credential SELECT。对 rollback-journal 写者 EXCLUSIVE 锁阻塞并发读者、上传请求跨 storage put 持有读事务的解释，与该失败形态相符。

代码中以下改动方向合理：
- 文件 SQLite 连接启用 WAL；
- storage put 前结束旧读事务；
- 最终写事务重新验证 lease 与幂等键；
- 锁冲突在剩余处理预算内有界重试；
- 超预算时返回契约内 503；
- API 层增加 OperationalError 的 503 处理。

修复后压力记录：无负载 8 轮共 32/32 全 201；CPU 负载 4 轮共 15/16 全 201，唯一非 201 为带 `audit_written=true` 的契约内 503 `process_budget_exceeded`，记录为零 500、零 `database is locked` 日志。该证据支持显著改善，但不能排除下述中间件路径缺口。

## 3. 阻塞项

### FRR-R1-1 — UploadAuthMiddleware 的认证数据库锁错误仍可能变成 500

固定快照中的调用路径：

1. `app/api.py` 将 `UploadAuthMiddleware` 注册为 ASGI 用户中间件。
2. `impl-snapshot/app/p0c_artifacts.py` 的 `UploadAuthMiddleware.__call__()` 在调用下游 `self.app(...)` 之前创建 Session 并执行 `authenticate(db, authorization)`。
3. 该处只捕获 `HTTPException`；`OperationalError` 会从用户中间件直接向外传播。
4. `app/api.py` 中的 `@app.exception_handler(OperationalError)` 位于 FastAPI 内部请求异常处理层。外层用户中间件抛出的异常不会回流到该内部处理器，因此不能依赖该 handler 将此认证错误映射为 503。

这不是泛化的理论风险：Rev1 记录的原始根因正是 `principal_auth.authenticate` 中 credential SELECT 遇到 `database is locked`。WAL 降低读写冲突，但并不意味着所有 SQLite 锁冲突都不再可能；而报告声称 API 层 handler 也覆盖 auth 路径，与当前 middleware 调用层级不符。

**要求关闭：**
1. 在 `UploadAuthMiddleware` 内显式捕获 SQLAlchemy `OperationalError`（或调整认证执行位置/异常边界），按契约返回结构化 503，例如 `database_unavailable`；确保 DB session 与其他已获取资源在异常路径正确释放。
2. 新增针对真实 ASGI middleware 层的回归测试：让 middleware 内的 `authenticate()` 抛出 `OperationalError`，断言客户端收到 503 和稳定错误体，而不是 500/空响应。不能只在 endpoint 内 monkeypatch `enqueue()` 来代替该路径。
3. 在相同四路并发压力条件下重跑修复后的复现 harness，并在最终实现 SHA 上重新运行全套测试，记录精确 collect/pass/fail/skip、EXIT 和 spool 清理结果。

### 次要证据缺口 — WAL 测试没有验证应用连接钩子

`test_file_sqlite_uses_wal` 使用原生 `sqlite3.connect()` 后手动执行 `PRAGMA journal_mode=WAL`，再验证 WAL 的读者行为。它证明 SQLite WAL 的语义，但没有启动应用的 SQLAlchemy engine，也没有验证 `app/db.py` 的 `connect` event listener 确实为实际 file-backed SQLite 连接设置 WAL。

**建议随上述修复补强：** 通过应用实际 engine / 连接池打开 file-backed SQLite 连接，读取 `PRAGMA journal_mode` 并断言为 `wal`；同时确认内存 SQLite 不被意外切换。当前测试不能作为应用钩子生效的直接证据。

## 4. 未关闭范围与 CI

- FRR-R1-1：**REVISE**，认证中间件异常路径尚未覆盖。
- FRR-R1-2：报告声称最终合并版全套回归包含平台连通测试；本轮接受其 449 collect / 448 passed / 1 skipped / EXIT=0 交付日志。
- FRR-R1-3：CI 独立核验不在本轮证据范围，仍为 **BLOCKED / 无可见记录**。固定交付 commit 的 GitHub Actions workflow runs 为 0，combined status entries 为 0。
- 环境边界：Python 3.12.3、隔离 PostgreSQL 16.2；`REDIS_URL` 未设置，与 CI 环境存在已披露差异。
- 未改生产、未注入密钥、未部署。

本复审检查了固定交付仓的报告、manifest、测试日志和实现快照；没有在独立环境启动 PostgreSQL 并重跑 449 项测试，也未独立重算 manifest 中全部 SHA256。

## 5. 最终 Verdict

**REVISE。** 448 passed / 1 skipped / EXIT=0 作为交付环境测试结果予以接受；但原根因涉及的认证中间件路径仍可能将 OperationalError 变成 500，FRR-R1-1 暂不关闭。请先补 middleware 层 503 回归与实际 engine WAL 验证，再以最终实现 SHA 重跑压力测试和全套回归。

本结论不否定已经通过的其他回归结果，不改变项目整体 PARTIAL 状态，也不构成生产部署或配置变更授权。
