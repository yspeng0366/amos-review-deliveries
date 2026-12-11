# Lane H PostgreSQL Matrix Revision 3 独立复审

- 复审日期：2026-12-11
- 交付仓：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`2e5cf59b587130d27d515b2a45980edd91e82f80`
- 交付文件：`parallel/lane-h-pg-matrix.md`
- 声明实现 SHA：`64dc9ef2b995bd9788427f6163755853b7290d5a`
- Verdict：**PASS（限定范围：Lane H PG 矩阵证据完整性）**

## 结论

Revision 3 已实质关闭 H-R2-1。本轮交付不再以“首轮 26 passed / 1 failed + 失败项单独补跑”拼接成 27/27，而是同时保留首轮失败原始日志，并提供第二次完整六文件矩阵运行的全量节点输出：27 项全部 PASSED，最终 summary 为 `27 passed, 3 warnings in 578.20s`，`EXIT=0`。

固定 commit 中已包含六个实际执行的 PG 测试文件、所需 helper、完整运行日志、首轮 flake 原始日志及 SHA256 manifest。报告记录 PostgreSQL 16.2 / UTF8、独立测试库、workspace 磁盘上的 TMPDIR、完整 pytest 命令与 27 个收集节点。证据结构和本轮固定交付内容足以支持 Lane H 所负责的“六文件 PG 矩阵证据完整性”验收。

因此本轮 **PASS limited scope**。这不是 CI PASS，也不是全项目 PostgreSQL 覆盖率、生产数据库或生产部署验收。

## H-R2-1 逐项复核

### 1. 六个测试入口和辅助源码已随固定交付提供

`evidence/MANIFEST_LANE_H_REV3.sha256` 列出报告、两份运行证据、六个测试入口及五个 helper：

- `impl-snapshot/tests/test_postgres_integration.py`
- `impl-snapshot/tests/test_p0b_postgres.py`
- `impl-snapshot/tests/test_p0c_postgres.py`
- `impl-snapshot/tests/test_p0c2_postgres.py`
- `impl-snapshot/tests/test_p0c2_pg_bound.py`
- `impl-snapshot/tests/test_pg12_crash_recovery.py`
- helpers：`pg_guard.py`、`pg_scenarios.py`、`pg_p0c_scenarios.py`、`pg_p0c2_scenarios.py`、`pg12_child.py`

上述文件均可在固定交付 commit 按路径读取。manifest 提供逐文件 SHA256；本复审确认清单覆盖关系及文件存在性，但未在独立执行环境重新计算所有 SHA256，也未从私有实现仓重新导出快照。

### 2. 完整运行命令、环境与收集节点已提供

`evidence/lane_h_rev3_tests.txt` 记录：
- Python 3.12.3、pytest 9.2.0；
- PostgreSQL 16.2 UTF8，独立数据库 `amos_h3_test`；
- `TMPDIR` 位于 workspace 磁盘，非 `/tmp` tmpfs；
- PG 测试库保护确认变量及脱敏后的连接配置；
- 六个测试文件的完整 `pytest -v` 命令；
- 27 个完整收集节点及每个节点的执行结果。

### 3. 首轮失败如实保留，完整重跑独立全绿

首轮日志 `evidence/lane_h_rev3_run1_flake.txt` 明确记录：
- 26 passed / 1 failed，EXIT=1；
- 失败为 `test_pg_download_timeout_audit_bounded_under_lock`；
- 失败发生在下载超时场景的无锁审计断言，`audit_written` 未如预期变为 true。

第二轮日志不是单项补跑，而是相同六文件完整命令再次运行：
- 27 个节点全部 PASSED；
- `27 passed, 3 warnings in 578.20s`；
- `EXIT=0`。

因此，第二轮构成一次完整、干净的矩阵全绿记录；首轮 flake 仍然保留为已观察到的时序波动，不应从工程风险记录中抹去。该 flake 在第二轮未复现，但当前证据不足以证明其根因已通过代码修复而永久消除。

### 4. 测试快照中的迁移 head 断言

`test_postgres_integration.py` 将旧的硬编码迁移版本断言改为从 Alembic ScriptDirectory 读取唯一 head，再与测试库 `alembic_version` 比较。这避免迁移继续推进后测试仍错误固定在历史版本 005；同时保留“数据库处于唯一迁移 head”的断言。此调整与当前矩阵目标一致。

## CI 与证据限制

- 固定交付 commit 的 push workflow runs：空。
- Combined status：空。
- CI 状态：**BLOCKED / 无可验证 CI 记录**，不得将本地 PG 27/27 结果写成 CI PASS。
- 本复审读取了交付仓固定 SHA 下的报告、manifest、完整运行日志、首轮失败日志和测试快照；未在独立 PostgreSQL 实例重新执行 578 秒矩阵，测试结果属于交付方提供、复审方核对的证据。
- manifest 的 SHA256 值已检查其清单结构和覆盖范围，但未在本复审环境重新计算每个文件的 SHA256。

## 最终裁定与范围

- H-R2-1：**CLOSED**。
- Lane H Revision 3：**PASS（限定 PG 矩阵证据完整性）**。
- 六文件矩阵本轮存在一次完整 27/27、EXIT=0 的 PostgreSQL 16.2 运行记录。
- 首轮 flake 仍应作为已观察到的非稳定性记录；如后续出现同类失败，应单独定位，不得以本次重跑覆盖。
- CI 仍 BLOCKED；Lane B 的 CI / PG 汇总状态以其最新独立复审为准。
- 不代表全项目 PG 矩阵、所有并发路径、生产数据库迁移、生产部署、Gateway 与 ChatGPT 平台连通或 Stage 6 E2E 已验收。

## 授权边界

本轮仅复审固定交付 SHA 的非生产测试证据。未执行生产数据库操作、生产迁移、生产部署或密钥注入；不授权 R11、M2-1B 或 Provider onboarding。
