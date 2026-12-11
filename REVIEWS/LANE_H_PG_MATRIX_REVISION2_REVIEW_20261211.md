# Lane H PostgreSQL Matrix Revision 2 独立复审

- 复审日期：2026-12-11
- 交付仓：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`6b6b4135229fb58aaa1504e3904c9644a685723d`
- 交付文件：`parallel/lane-h-pg-matrix.md`
- 声明实现 SHA：`ffee46f6e2cc2d624ab2ab16a61e3ff75f83f392`
- Verdict：**REVISE**

## 结论

Revision 2 的测试环境处理方向合理：使用独立 PostgreSQL 16.2 / UTF8 实例，避免共享 PG 实例竞争；识别出 50MB 上传用的临时 artifact store 落在已接近满载的 `/tmp` tmpfs，随后把临时目录切到 workspace 磁盘并单独重跑失败用例，得到 1 passed。

但本次交付不足以复核“六文件全套 PG 矩阵 27/27 通过”这一结论。证据日志只保留了失败摘要和单项重跑摘要，没有原始完整 pytest 命令、完整收集/执行结果、26 个通过用例的名称，也没有交付其余五个矩阵测试文件或其哈希。当前 manifest 仅列出一个 `test_p0c2_postgres.py`，不能把声明的六文件矩阵与固定实现 SHA 完整对应起来。

因此，本轮认可独立 PG 实例与临时目录问题的定位，也认可单项复跑成功的记录；但不接受全套矩阵已可复现地通过。阻塞为 H-R2-1。

## 已确认的进展

### 1. PostgreSQL 实例隔离

交付记录声明本轮使用 PostgreSQL 16.2、UTF8、独立数据库 `amos_h2_test`，监听于本地专用端口；并明确说明首次 SQL_ASCII 初始化导致 psycopg bytes 类型错误，随后重建 UTF8 实例。此记录比上一轮共享实例并发测试更有针对性。

### 2. 临时目录根因与单项复跑

日志记录首轮矩阵为 26 passed / 1 failed，失败项为 `test_pg_p0c2_migration_and_scenarios`，返回 `storage_unavailable`。交付报告将其归因于 50MB 上传使用的 artifact store 位于 `/tmp`，当时 tmpfs 空间不足。

随后把 `TMPDIR` 改到 workspace 磁盘，单独重跑该失败项，记录为 1 passed / 159.53s。该处理能解释首轮失败为何具有环境相关性，也为失败项提供了修复环境后的正向证据。

### 3. 已交付测试入口检查

固定 commit 中的 `impl-snapshot/tests/test_p0c2_postgres.py` 确实：
- 使用 `AMOS_PG_ADMIN_URL` 创建并清理临时数据库；
- 先执行 Alembic upgrade 007，再植入历史 artifact 数据；
- upgrade head 后验证迁移回填；
- 执行 `tests/pg_p0c2_scenarios.py`；
- downgrade 007 后再次 upgrade head。

但该文件只覆盖 P0-C2 的 PostgreSQL 集成入口，不能单独代表报告列出的 integration / P0-B / P0-C / P0-C2 / PG-bound / PG12 crash 六组测试均已在本轮执行。

## 阻塞项

### H-R2-1：全套 PG 矩阵的执行证据和源码清单不完整

当前证据存在三处缺口：

1. `evidence/lane_h_rev2_tests.txt` 没有记录完整 pytest 命令及参数；首轮输出仅包含失败摘要和总数，没有 26 个通过项的节点 ID、各测试文件统计或完整终端输出。
2. `evidence/MANIFEST_LANE_H_REV2.sha256` 只列出报告、日志和 `test_p0c2_postgres.py` 三个文件；报告声称运行的其余五个测试文件没有随交付快照提供，也没有对应 SHA256。
3. “26 passed / 1 failed + 单项重跑 1 passed = 实质 27/27”可以作为跨两次运行的结果汇总，但首轮整套命令仍然 EXIT=1。它不能写成一次完整、干净的 27/27 全绿矩阵；需要明确区分“首轮 26 passed、1 环境失败”与“失败项在调整 TMPDIR 后单项通过”。

**要求 Revision 3 关闭：**

- 提供本轮六个实际执行测试文件的准确相对路径与 SHA256，确保都对应声明的实现 SHA；
- 补全原始 pytest 命令、环境变量（敏感值脱敏）、PG 实例版本/编码信息；
- 提供完整首轮输出，至少包含收集数、所有测试节点结果、最终 summary 与 exit code；
- 提供单项重跑的完整命令和输出，并明确它是环境调整后的补跑，不覆盖首轮 exit 1；
- 最好在空间充足的独立 PG16 实例和 workspace 临时目录下，从干净 worktree 重跑完整六文件矩阵，给出一次 EXIT=0 的完整结果。若受资源限制无法整套重跑，则保留 PARTIAL，不宣称全套矩阵 PASS。

## CI 与范围

- 固定交付 commit 的 push workflow runs 为空，combined status 为空：CI **BLOCKED / 未提供可验证记录**。
- 本次不据此判定实现失败；但 PG 本地矩阵结果不能替代 CI。
- 当前 verdict 仅针对 Lane H Revision 2 的 PG 矩阵证据完整性，不推翻其他泳道已通过的限定范围 verdict。
- 不代表生产数据库验证、生产迁移、生产部署或最终端到端验收。

## 授权边界

本轮仅复审非生产测试证据。未授权生产数据库操作、生产迁移、生产部署、密钥注入、R11、M2-1B 或 Provider onboarding。
