# PG 当前版本补跑复审 Revision 1

- Verdict: **PASS（限定范围）**
- 复审对象交付仓固定 commit: `12fa767674c51c8eecbc2573c0e1346288072d06`
- 交付报告: `parallel/PG_RERUN_REPORT.md`
- 报告声明实现版本: `617368a0d5fc0a0d89f5b97800ab65ddb3fc5031`
- 复审日期: 2026-12-11

## 1. 复审结论

接受本轮 PostgreSQL 当前版本补跑证据。PG 矩阵六文件 27/27 passed，Gateway→Hub→artifact 集成链 PG 版 2/2 passed，两个原始日志均记录 EXIT=0。此前全局集成验证的 PG 未覆盖缺口，在本轮得到限定范围补齐。

本 verdict 只接受上述 PG 测试证据，不等于整个项目、所有泳道或生产部署通过。

## 2. 已核对证据

固定 SHA 下检查：
- `parallel/PG_RERUN_REPORT.md`
- `evidence/pg_rerun_matrix.txt`
- `evidence/pg_rerun_integration.txt`
- `evidence/pg_rerun_integration_conftest.py`
- `evidence/MANIFEST_PG_RERUN.sha256`
- `impl-snapshot/app/db.py`
- `impl-snapshot/tests/test_integration_validation.py`
- `impl-snapshot/tests/test_postgres_integration.py`

### PG 矩阵

- PostgreSQL 16.2，UTF8，隔离实例，独立测试数据库 `amos_h3_test`。
- 命令覆盖 `test_postgres_integration.py`、P0-B、P0-C、P0-C2、PG bounded timeout、PG12 crash recovery 六个测试文件。
- 原始日志列出 27 个 collected 节点，逐项均为 PASSED；汇总 27 passed，211.60s，EXIT=0。
- 覆盖真实 PG CRUD/schema、迁移场景、并发 dispatch、lease takeover/fencing、token rejection、turn isolation/conversation lock、P0-C2 timeout audit bounded、SIGKILL crash recovery。

### 集成链 PG 版

- 独立数据库 `amos_integration_test`，PostgreSQL 16.2。
- PG conftest 变体将 DATABASE_URL 指向该 PG 数据库，保留 fixture 初始化与 ADMIN principal/credential seed；原始测试模块使用真实 Gateway ASGI transport 接入 Hub app，而非 mock Hub。
- 两个集成测试均通过：完整 Gateway→Hub→artifact 生命周期，以及 cancel/lease expiry 路径；2 passed，6.15s，EXIT=0。
- 报告明确说明本轮没有把之前的 35 项 SQLite/混合套件结果冒充为 PG 结果；Lane E/A/F/G/C 套件未在本轮 PG 后端重跑。该区分正确。

## 3. 限定与未独立验证项

1. 本复审检查了交付快照、日志和 manifest 内容，但未在审查环境重新启动 PostgreSQL 并独立复跑这 29 项测试。
2. 私有实现仓 `yspeng0366/amos-hub-impl` 对实现 SHA `617368a0d5fc0a0d89f5b97800ab65ddb3fc5031` 的 GitHub commit 查询返回 404；因此无法从当前连接独立验证该提交对象及其 CI。
3. manifest 提供了报告、日志、conftest、db.py 与测试文件的 SHA256 清单；本次核对了清单及文件存在/内容，但未在独立容器中重算所有 SHA256。
4. 交付仓该固定 commit 的 push workflow runs 为空，combined status 为空。CI 维持 BLOCKED，不得记为 PASS。
5. 本轮 PG 集成链的测试 fixture 使用 metadata drop_all/create_all 初始化测试库；迁移验证由独立 PG 矩阵中的迁移测试承担。不能把两者混为同一项迁移验收。

## 4. 当前项目状态与后续边界

- 当前实现版本 PG 矩阵：PASS（交付证据；审查方未独立复跑）。
- 当前实现版本 PG 集成链：PASS（交付证据；审查方未独立复跑）。
- 本轮 PG 覆盖以外的泳道完整 PG 回归：未证明。
- CI 独立核验：BLOCKED。
- 真实 ChatGPT 平台 MCP 双向连通/无人值守结果回传：BLOCKED。
- Cue 真实 API 闭环：BLOCKED，未注入 Manus Key。
- Gateway 跨主机多副本共享状态：BLOCKED。
- 生产 migration、生产部署、生产凭据注入：未授权、未执行。

## 5. 最终 Verdict

**PASS（限定范围：PG 当前版本矩阵 27 项 + PG 集成链 2 项补跑证据）。**

本次无需为同一 PG 补跑范围重复提交 Revision 2。下一步应继续解决真实 ChatGPT 平台双向连通、Cue 真实闭环、跨主机状态方案和 CI 可独立核验问题；不要将本 verdict 解释为生产发布许可。
