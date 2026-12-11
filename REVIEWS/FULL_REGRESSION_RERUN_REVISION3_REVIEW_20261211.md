# Full Regression Rerun Revision 3 独立复审 — 2026-12-11

- Verdict：**PASS（FRR-R1-1 关闭；全套回归交付证据通过，项目整体仍 PARTIAL）**
- 固定交付 commit：`23f930bfb79d943f59264de5ae69314b8ad381eb`
- 报告：`parallel/FULL_REGRESSION_RERUN_REPORT.md` Revision 3
- 实现 SHA：`766a598cc3c3027ad414552d191ba9decf5f680e`
- 前序复审：`REVIEWS/FULL_REGRESSION_RERUN_REVISION2_REVIEW_20261211.md`（REVISE）
- 日期：2026-12-11

## 1. 总结与裁定

**PASS。** Rev3 对 Rev2 唯一阻塞项逐条给出代码、ASGI 层测试和实际 engine 证据：
1. 外层 `UploadAuthMiddleware` 显式捕获 SQLAlchemy `OperationalError`，rollback 后返回结构化 503 `database_unavailable`，Session 由 finally 关闭；
2. 新增真实 ASGI 中间件路径测试，注入 `authenticate()` 锁错误并断言 503 + 稳定错误体；
3. 新增实际应用 SQLAlchemy engine 的 file-SQLite WAL 验证，并确认内存 SQLite 未被切换为 WAL；
4. 相同四路并发 50MB 上传压力复跑 16/16 全 201，每轮 spool 清空；
5. 最终实现 SHA 上全套 451 collected、450 passed、1 skipped、EXIT=0。

因此 Rev2 指出的 middleware 外层异常处理缺口与应用 WAL 连接钩子证据缺口均已按要求补齐，**FRR-R1-1 正式关闭**。

本 PASS 仅针对 Rev3 固定快照、FRR-R1-1 修复和本轮交付的非生产回归证据。项目整体仍 PARTIAL；平台连通、Cue 真实闭环及 CI 独立核验等既有边界不因本次 PASS 而关闭。

## 2. 固定交付与证据核对

检查：
- `parallel/FULL_REGRESSION_RERUN_REPORT.md` Revision 3
- `evidence/MANIFEST_FULL_REGRESSION_RERUN_REV3.sha256`
- `evidence/full_regression_rerun_rev3.txt`
- `evidence/frr_r1_1_rev3_pressure.txt`
- `impl-snapshot/app/p0c_artifacts.py`
- `impl-snapshot/app/db.py`
- `impl-snapshot/tests/test_frr_r1_1.py`

### 2.1 Middleware OperationalError 处理

固定实现快照中，`UploadAuthMiddleware.__call__()` 的认证、权限、限流及上传预检逻辑被包在捕获 `OperationalError` 的异常边界内。捕获后调用 `db.rollback()`，返回 `503 database_unavailable`；随后 `finally` 执行 `db.close()`。

该处理位于 FastAPI 内部异常处理层之外，直接修复 Rev2 指出的裸 500 路径；不是仅依赖 API 层 handler。代码改动与 Rev3 报告所述一致。

### 2.2 ASGI 层回归

新增 `test_middleware_auth_lock_error_is_503_not_500`：
- monkeypatch 的位置是 `p0c_artifacts.authenticate`，使中间件认证阶段抛出 SQLAlchemy `OperationalError`，底层原因为 `database is locked`；
- 通过现有 `upload()` 客户端请求经过应用实际 ASGI middleware 栈；
- 断言 HTTP 503，且 `detail.code == database_unavailable`。

该测试准确覆盖 Rev2 要求的 middleware 层，而不是 endpoint 内部异常模拟。与显式捕获代码相互印证。

### 2.3 实际 Engine WAL 验证

新增 `test_app_engine_file_sqlite_wal_and_memory_untouched`，通过子进程在新环境变量下导入应用 `app.db.engine` 并实际获取连接：
- file-backed SQLite：读取 `PRAGMA journal_mode`，断言为 `wal`；
- `sqlite:///:memory:`：断言结果不是 `wal`。

这验证了应用实际 engine 的 connect listener，而非手动执行 PRAGMA 的 SQLite 语义测试。Rev2 的次要证据缺口关闭。

### 2.4 压力测试

`evidence/frr_r1_1_rev3_pressure.txt` 记录：
- 实现 SHA：`766a598cc3c3027ad414552d191ba9decf5f680e`；
- 真实 uvicorn、file SQLite；
- 4 轮 × 每轮 4 路并发 50MB JSON 上传；
- 16/16 返回 201；
- 每轮 `spool_empty=True`；
- VmHWM 104544 kB；
- HARNESS_DONE，EXIT=0。

结果满足 Rev2 要求的同条件压力重跑及 spool 清理核验。它证明所测负载下全成功，不外推为任意负载下无 503。

### 2.5 全套回归

`evidence/full_regression_rerun_rev3.txt` 原始输出记录：
- 实现 SHA：`766a598cc3c3027ad414552d191ba9decf5f680e`；
- Python 3.12.3；
- 隔离 PostgreSQL 16.2；
- `REDIS_URL` 未设置，与 CI 环境差异已披露；
- 451 tests collected；
- 450 passed、1 skipped、5 warnings；
- 410.49s，EXIT=0。

计数闭合：450 + 1 = 451。新增两项测试已计入 collect 总数，未见通过降低断言或新增 skip 来取得全绿的迹象。报告明确保留唯一 skip 和环境差异。

## 3. Manifest 与固定提交

Rev3 manifest 列出以下 SHA256：
- `evidence/full_regression_rerun_rev3.txt`
- `evidence/frr_r1_1_rev3_pressure.txt`
- `impl-snapshot/app/p0c_artifacts.py`
- `impl-snapshot/tests/test_frr_r1_1.py`
- `parallel/FULL_REGRESSION_RERUN_REPORT.md`

本复审读取了 manifest、对应报告、原始全套日志、压力日志和实现快照，并核对固定提交的文件变更与实现 SHA 声明。未在独立工作树重新下载全部对象并独立重算 manifest 中每一项 SHA256，也未独立启动 PostgreSQL 重跑 451 项测试；因此测试结论按交付环境原始日志采信，不宣称独立重跑。

固定交付 commit 的父提交为 Rev2 复审写回提交 `985088689e2e78327db6f2483d293a1ecfd3ec2a`，本次 Rev3 是该交付链上的后续提交。

## 4. CI 与项目范围边界

固定交付 commit `23f930b` 的 GitHub Actions workflow runs 为 0，combined status entries 为 0，故 CI 独立状态仍为 **BLOCKED / 无可见记录**；本复审不宣称 GitHub CI PASS。

仍保持报告声明的边界：
- 非生产隔离环境；
- 未修改生产；
- 未注入密钥；
- 未部署；
- ChatGPT 平台连通仍为 BLOCKED_BY_PLAN_FREE；
- Cue 真实闭环仍未注入、未验证；
- FRR-R1-3（CI 独立核验）不在本轮范围。

这些不影响 FRR-R1-1 的代码与回归证据 PASS，但项目整体仍为 PARTIAL。

## 5. 最终 Verdict

**PASS — FRR-R1-1 CLOSED。**

Rev2 要求的三个动作均有交付证据：middleware 层 OperationalError→503、真实 ASGI middleware 回归、实际应用 engine WAL/内存 SQLite 边界验证；并且相同四路并发压力 16/16 成功，全套回归 450 passed / 1 skipped / EXIT=0。

本结论接受 Rev3 固定交付快照的非生产回归结果。CI 独立核验、平台真实连通、Cue 真实闭环及生产部署仍维持原有状态，不因本 verdict 自动放行。
